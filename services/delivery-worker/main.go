package main

import (
	"bytes"
	"context"
	"encoding/json"
	"fmt"
	"github.com/aws/aws-sdk-go-v2/aws"
	"github.com/aws/aws-sdk-go-v2/config"
	"github.com/aws/aws-sdk-go-v2/credentials"
	"github.com/aws/aws-sdk-go-v2/service/dynamodb"
	"github.com/aws/aws-sdk-go-v2/service/dynamodb/types"
	"github.com/aws/aws-sdk-go-v2/service/sqs"
	sqstypes "github.com/aws/aws-sdk-go-v2/service/sqs/types"
	"github.com/prometheus/client_golang/prometheus"
	"github.com/prometheus/client_golang/prometheus/promhttp"
	"log"
	"math"
	"net/http"
	"net/smtp"
	"os"
	"os/signal"
	"strconv"
	"sync"
	"syscall"
	"time"
)

type QueueMessage struct {
	MessageID string `json:"message_id"`
	TraceID   string `json:"trace_id"`
	From      string `json:"from"`
	To        string `json:"to"`
	Subject   string `json:"subject"`
	Body      string `json:"body"`
}

type AIResponse struct {
	SpamScore float64 `json:"spam_score"`
	IsSpam    bool    `json:"is_spam"`
	Priority  string  `json:"priority"`
}

type CircuitBreaker struct {
	mu           sync.Mutex
	failures     int
	maxFailures  int
	openUntil    time.Time
	resetTimeout time.Duration
}

func (cb *CircuitBreaker) Allow() bool {
	cb.mu.Lock()
	defer cb.mu.Unlock()
	return !time.Now().Before(cb.openUntil)
}

func (cb *CircuitBreaker) RecordSuccess() {
	cb.mu.Lock()
	defer cb.mu.Unlock()
	cb.failures = 0
}

func (cb *CircuitBreaker) RecordFailure() {
	cb.mu.Lock()
	defer cb.mu.Unlock()
	cb.failures++
	if cb.failures >= cb.maxFailures {
		cb.openUntil = time.Now().Add(cb.resetTimeout)
		cb.failures = 0
		aiFallbackTotal.WithLabelValues("circuit_open").Inc()
	}
}

var (
	deliveredTotal = prometheus.NewCounterVec(
		prometheus.CounterOpts{
			Name: "worker_messages_processed_total",
			Help: "Total messages processed by outcome (delivered, retrying, bounced, skipped_duplicate)",
		},
		[]string{"outcome"},
	)
	deliveryDuration = prometheus.NewHistogram(
		prometheus.HistogramOpts{
			Name:    "worker_delivery_duration_seconds",
			Help:    "Downstream delivery duration in seconds",
			Buckets: prometheus.DefBuckets,
		},
	)
	aiDuration = prometheus.NewHistogram(
		prometheus.HistogramOpts{
			Name:    "worker_ai_inference_duration_seconds",
			Help:    "AI classifier HTTP call duration in seconds",
			Buckets: []float64{0.005, 0.01, 0.025, 0.05, 0.1, 0.2, 0.5},
		},
	)
	aiFallbackTotal = prometheus.NewCounterVec(
		prometheus.CounterOpts{
			Name: "worker_ai_fallback_total",
			Help: "Number of times AI classification fell back to unscored",
		},
		[]string{"reason"},
	)
)

func init() {
	prometheus.MustRegister(deliveredTotal, deliveryDuration, aiDuration, aiFallbackTotal)
}

func getenv(key, fallback string) string {
	if v := os.Getenv(key); v != "" {
		return v
	}
	return fallback
}

func loadAWSClients(ctx context.Context) (*dynamodb.Client, *sqs.Client) {
	region := getenv("AWS_REGION", "us-east-1")
	endpoint := os.Getenv("AWS_ENDPOINT_URL")
	opts := []func(*config.LoadOptions) error{config.WithRegion(region)}
	if endpoint != "" {
		opts = append(opts, config.WithCredentialsProvider(
			credentials.NewStaticCredentialsProvider("test", "test", ""),
		))
	}
	cfg, err := config.LoadDefaultConfig(ctx, opts...)
	if err != nil {
		log.Fatalf("failed to load AWS config: %v", err)
	}
	ddb := dynamodb.NewFromConfig(cfg, func(o *dynamodb.Options) {
		if endpoint != "" {
			o.BaseEndpoint = aws.String(endpoint)
		}
	})
	sqsClient := sqs.NewFromConfig(cfg, func(o *sqs.Options) {
		if endpoint != "" {
			o.BaseEndpoint = aws.String(endpoint)
		}
	})
	return ddb, sqsClient
}

func classifyMessage(ctx context.Context, client *http.Client, aiURL string, cb *CircuitBreaker, msg QueueMessage) (string, string) {
	if aiURL == "" {
		return "disabled", "standard"
	}
	if !cb.Allow() {
		aiFallbackTotal.WithLabelValues("circuit_short_circuit").Inc()
		return "unscored", "standard"
	}
	start := time.Now()
	bodyBytes, _ := json.Marshal(map[string]string{
		"subject": msg.Subject,
		"body":    msg.Body,
	})
	req, err := http.NewRequestWithContext(ctx, http.MethodPost, aiURL+"/classify", bytes.NewReader(bodyBytes))
	if err != nil {
		cb.RecordFailure()
		return "unscored", "standard"
	}
	req.Header.Set("Content-Type", "application/json")
	resp, err := client.Do(req)
	aiDuration.Observe(time.Since(start).Seconds())
	if err != nil {
		cb.RecordFailure()
		aiFallbackTotal.WithLabelValues("timeout_or_error").Inc()
		return "unscored", "standard"
	}
	defer resp.Body.Close()
	if resp.StatusCode != http.StatusOK {
		cb.RecordFailure()
		aiFallbackTotal.WithLabelValues("http_error").Inc()
		return "unscored", "standard"
	}
	var aiResp AIResponse
	if err := json.NewDecoder(resp.Body).Decode(&aiResp); err != nil {
		cb.RecordFailure()
		return "unscored", "standard"
	}
	cb.RecordSuccess()
	return fmt.Sprintf("%.4f", aiResp.SpamScore), aiResp.Priority
}

func deliverSMTP(addr string, msg QueueMessage, spamScore, priority string) error {
	raw := fmt.Sprintf(
		"From: %s\r\nTo: %s\r\nSubject: %s\r\nX-Message-Id: %s\r\nX-Trace-Id: %s\r\nX-Spam-Score: %s\r\nX-Priority: %s\r\nMIME-Version: 1.0\r\nContent-Type: text/plain; charset=\"utf-8\"\r\n\r\n%s\r\n",
		msg.From, msg.To, msg.Subject, msg.MessageID, msg.TraceID, spamScore, priority, msg.Body,
	)
	return smtp.SendMail(addr, nil, msg.From, []string{msg.To}, []byte(raw))
}

func deliverHTTP(client *http.Client, sinkURL string, msg QueueMessage, spamScore, priority string) error {
	payload, _ := json.Marshal(map[string]string{
		"message_id": msg.MessageID,
		"trace_id":   msg.TraceID,
		"from":       msg.From,
		"to":         msg.To,
		"subject":    msg.Subject,
		"spam_score": spamScore,
		"priority":   priority,
	})
	resp, err := client.Post(sinkURL+"/deliver", "application/json", bytes.NewReader(payload))
	if err != nil {
		return err
	}
	defer resp.Body.Close()
	if resp.StatusCode >= 300 {
		return fmt.Errorf("mock-smtp returned HTTP %d", resp.StatusCode)
	}
	return nil
}

func main() {
	ctx, stop := signal.NotifyContext(context.Background(), os.Interrupt, syscall.SIGTERM)
	defer stop()
	ddb, sqsClient := loadAWSClients(ctx)
	tableName := getenv("DYNAMODB_TABLE", "mail-messages")
	queueURL := getenv("SQS_QUEUE_URL", "http://localstack:4566/000000000000/mail-main-queue")
	dlqURL := getenv("SQS_DLQ_URL", "http://localstack:4566/000000000000/mail-dlq")
	deliveryMode := getenv("DELIVERY_MODE", "smtp")
	smtpAddr := getenv("SMTP_ADDR", "mailpit:1025")
	mockSinkURL := getenv("MOCK_SMTP_URL", "http://mock-smtp:8082")
	aiURL := getenv("AI_CLASSIFIER_URL", "http://ai-classifier:8000")
	metricsPort := getenv("METRICS_PORT", "9091")
	concurrency, _ := strconv.Atoi(getenv("WORKER_CONCURRENCY", "4"))
	go func() {
		mux := http.NewServeMux()
		mux.Handle("/metrics", promhttp.Handler())
		mux.HandleFunc("/health", func(w http.ResponseWriter, r *http.Request) {
			w.WriteHeader(http.StatusOK)
			w.Write([]byte("ok"))
		})
		log.Printf("worker metrics listening on :%s", metricsPort)
		if err := http.ListenAndServe(":"+metricsPort, mux); err != nil {
			log.Printf("metrics server stopped: %v", err)
		}
	}()
	aiClient := &http.Client{Timeout: 200 * time.Millisecond}
	sinkClient := &http.Client{Timeout: 5 * time.Second}
	cb := &CircuitBreaker{maxFailures: 5, resetTimeout: 10 * time.Second}
	updateState := func(msgID, status, spamScore string) {
		now := time.Now().UTC().Format(time.RFC3339Nano)
		_, err := ddb.UpdateItem(ctx, &dynamodb.UpdateItemInput{
			TableName: aws.String(tableName),
			Key: map[string]types.AttributeValue{
				"message_id": &types.AttributeValueMemberS{Value: msgID},
			},
			UpdateExpression: aws.String("SET #s = :st, #v = if_not_exists(#v, :zero) + :one, attempts = if_not_exists(attempts, :zero) + :one, spam_score = :sp, updated_at = :ts"),
			ExpressionAttributeNames: map[string]string{
				"#s": "status",
				"#v": "version",
			},
			ExpressionAttributeValues: map[string]types.AttributeValue{
				":st":   &types.AttributeValueMemberS{Value: status},
				":one":  &types.AttributeValueMemberN{Value: "1"},
				":zero": &types.AttributeValueMemberN{Value: "0"},
				":sp":   &types.AttributeValueMemberS{Value: spamScore},
				":ts":   &types.AttributeValueMemberS{Value: now},
			},
		})
		if err != nil {
			log.Printf("dynamodb UpdateItem failed for %s: %v", msgID, err)
		}
	}
	// Background DLQ consumer marks permanently failed messages as BOUNCED
	go func() {
		for ctx.Err() == nil {
			out, err := sqsClient.ReceiveMessage(ctx, &sqs.ReceiveMessageInput{
				QueueUrl:            aws.String(dlqURL),
				MaxNumberOfMessages: 10,
				WaitTimeSeconds:     5,
			})
			if err != nil {
				time.Sleep(2 * time.Second)
				continue
			}
			for _, m := range out.Messages {
				var qm QueueMessage
				if json.Unmarshal([]byte(*m.Body), &qm) == nil {
					updateState(qm.MessageID, "BOUNCED", "dlq")
					deliveredTotal.WithLabelValues("bounced").Inc()
					log.Printf("[DLQ] marked message %s as BOUNCED", qm.MessageID)
				}
				sqsClient.DeleteMessage(ctx, &sqs.DeleteMessageInput{
					QueueUrl:      aws.String(dlqURL),
					ReceiptHandle: m.ReceiptHandle,
				})
			}
		}
	}()
	var wg sync.WaitGroup
	for i := 0; i < concurrency; i++ {
		wg.Add(1)
		go func(workerID int) {
			defer wg.Done()
			log.Printf("worker-%d started (mode=%s)", workerID, deliveryMode)
			for ctx.Err() == nil {
				out, err := sqsClient.ReceiveMessage(ctx, &sqs.ReceiveMessageInput{
					QueueUrl:            aws.String(queueURL),
					MaxNumberOfMessages: 10,
					WaitTimeSeconds:     5,
					MessageSystemAttributeNames: []sqstypes.MessageSystemAttributeName{
						sqstypes.MessageSystemAttributeNameApproximateReceiveCount,
					},
				})
				if err != nil {
					log.Printf("worker-%d SQS receive error: %v", workerID, err)
					time.Sleep(2 * time.Second)
					continue
				}
				for _, m := range out.Messages {
					var qm QueueMessage
					if err := json.Unmarshal([]byte(*m.Body), &qm); err != nil {
						log.Printf("malformed SQS message: %v", err)
						continue
					}
					// 1. Idempotency check in DynamoDB before delivering
					itemOut, err := ddb.GetItem(ctx, &dynamodb.GetItemInput{
						TableName: aws.String(tableName),
						Key: map[string]types.AttributeValue{
							"message_id": &types.AttributeValueMemberS{Value: qm.MessageID},
						},
					})
					if err == nil && itemOut.Item != nil {
						if st, ok := itemOut.Item["status"].(*types.AttributeValueMemberS); ok && st.Value == "DELIVERED" {
							deliveredTotal.WithLabelValues("skipped_duplicate").Inc()
							sqsClient.DeleteMessage(ctx, &sqs.DeleteMessageInput{
								QueueUrl:      aws.String(queueURL),
								ReceiptHandle: m.ReceiptHandle,
							})
							continue
						}
					}
					// 2. Optional AI spam/priority scoring behind 200ms circuit breaker
					spamScore, priority := classifyMessage(ctx, aiClient, aiURL, cb, qm)
					// 3. Deliver downstream
					dStart := time.Now()
					var deliverErr error
					if deliveryMode == "http" {
						deliverErr = deliverHTTP(sinkClient, mockSinkURL, qm, spamScore, priority)
					} else {
						deliverErr = deliverSMTP(smtpAddr, qm, spamScore, priority)
					}
					deliveryDuration.Observe(time.Since(dStart).Seconds())
					if deliverErr != nil {
						log.Printf("worker-%d delivery failed for %s: %v", workerID, qm.MessageID, deliverErr)
						updateState(qm.MessageID, "RETRYING", spamScore)
						deliveredTotal.WithLabelValues("retrying").Inc()
						rc, _ := strconv.Atoi(m.Attributes["ApproximateReceiveCount"])
						backoff := int32(math.Min(30, math.Pow(2, float64(rc))))
						sqsClient.ChangeMessageVisibility(ctx, &sqs.ChangeMessageVisibilityInput{
							QueueUrl:          aws.String(queueURL),
							ReceiptHandle:     m.ReceiptHandle,
							VisibilityTimeout: backoff,
						})
						continue
					}
					// 4. Success: update DynamoDB state & acknowledge SQS
					updateState(qm.MessageID, "DELIVERED", spamScore)
					deliveredTotal.WithLabelValues("delivered").Inc()
					sqsClient.DeleteMessage(ctx, &sqs.DeleteMessageInput{
						QueueUrl:      aws.String(queueURL),
						ReceiptHandle: m.ReceiptHandle,
					})
				}
			}
		}(i)
	}
	wg.Wait()
	log.Println("delivery-worker shut down cleanly")
}
