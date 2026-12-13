package main

import (
	"context"
	"encoding/json"
	"errors"
	"log"
	"net/http"
	"os"
	"strconv"
	"time"
	"bytes"

	"github.com/aws/aws-sdk-go-v2/aws"
	"github.com/aws/aws-sdk-go-v2/config"
	"github.com/aws/aws-sdk-go-v2/credentials"
	"github.com/aws/aws-sdk-go-v2/service/dynamodb"
	"github.com/aws/aws-sdk-go-v2/service/dynamodb/types"
	"github.com/aws/aws-sdk-go-v2/service/sqs"
	sqstypes "github.com/aws/aws-sdk-go-v2/service/sqs/types"
	"github.com/gin-gonic/gin"
	"github.com/google/uuid"
	"github.com/prometheus/client_golang/prometheus"
	"github.com/prometheus/client_golang/prometheus/promhttp"
)

type MailRequest struct {
	From    string `json:"from" binding:"required,email"`
	To      string `json:"to" binding:"required,email"`
	Subject string `json:"subject" binding:"required"`
	Body    string `json:"body" binding:"required"`
}

type QueueMessage struct {
	MessageID string `json:"message_id"`
	TraceID   string `json:"trace_id"`
	From      string `json:"from"`
	To        string `json:"to"`
	Subject   string `json:"subject"`
	Body      string `json:"body"`
}

var (
	reqTotal = prometheus.NewCounterVec(
		prometheus.CounterOpts{
			Name: "edge_ingestion_requests_total",
			Help: "Total mail ingestion HTTP requests by status code",
		},
		[]string{"status"},
	)
	reqDuration = prometheus.NewHistogram(
		prometheus.HistogramOpts{
			Name:    "edge_ingestion_duration_seconds",
			Help:    "Edge ingestion request latency in seconds",
			Buckets: prometheus.DefBuckets,
		},
	)
	syncReqDuration = prometheus.NewHistogram(
		prometheus.HistogramOpts{
			Name:    "edge_sync_duration_seconds",
			Help:    "Synchronous direct-delivery request latency in seconds",
			Buckets: prometheus.DefBuckets,
		},
	)
)

func init() {
	prometheus.MustRegister(reqTotal, reqDuration, syncReqDuration)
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

	opts := []func(*config.LoadOptions) error{
		config.WithRegion(region),
	}
	// Use static dummy creds only when pointing at LocalStack
	if endpoint != "" {
		opts = append(opts, config.WithCredentialsProvider(
			credentials.NewStaticCredentialsProvider("test", "test", ""),
		))
	}

	cfg, err := config.LoadDefaultConfig(ctx, opts...)
	if err != nil {
		log.Fatalf("failed to load AWS config: %v", err)
	}

	ddbClient := dynamodb.NewFromConfig(cfg, func(o *dynamodb.Options) {
		if endpoint != "" {
			o.BaseEndpoint = aws.String(endpoint)
		}
	})
	sqsClient := sqs.NewFromConfig(cfg, func(o *sqs.Options) {
		if endpoint != "" {
			o.BaseEndpoint = aws.String(endpoint)
		}
	})
	return ddbClient, sqsClient
}

func main() {
	ctx := context.Background()
	ddb, sqsClient := loadAWSClients(ctx)

	tableName := getenv("DYNAMODB_TABLE", "mail-messages")
	queueURL := getenv("SQS_QUEUE_URL", "http://localstack:4566/000000000000/mail-main-queue")
	port := getenv("PORT", "8080")
	mockSinkURL := getenv("MOCK_SMTP_URL", "http://mock-smtp:8082")
	syncClient := &http.Client{
		Timeout: 10 * time.Second,
		Transport: &http.Transport{
			MaxIdleConns:        200,
			MaxIdleConnsPerHost: 200,
		},
	}
	gin.SetMode(gin.ReleaseMode)
	r := gin.New()
	r.Use(gin.Recovery())

	r.GET("/health", func(c *gin.Context) {
		c.JSON(http.StatusOK, gin.H{"status": "ok", "service": "edge-ingestion"})
	})

	r.GET("/metrics", gin.WrapH(promhttp.Handler()))

	// POST /v1/messages — Async decoupled ingestion
	r.POST("/v1/messages", func(c *gin.Context) {
		start := time.Now()
		var req MailRequest
		if err := c.ShouldBindJSON(&req); err != nil {
			reqTotal.WithLabelValues("400").Inc()
			c.JSON(http.StatusBadRequest, gin.H{"error": err.Error()})
			return
		}

		msgID := c.GetHeader("Idempotency-Key")
		if msgID == "" {
			msgID = uuid.NewString()
		}
		traceID := c.GetHeader("X-Trace-Id")
		if traceID == "" {
			traceID = uuid.NewString()
		}
		now := time.Now().UTC().Format(time.RFC3339Nano)

		// 1. Conditional DynamoDB write: prevents duplicate enqueues for same Idempotency-Key
		_, err := ddb.PutItem(c.Request.Context(), &dynamodb.PutItemInput{
			TableName: aws.String(tableName),
			Item: map[string]types.AttributeValue{
				"message_id": &types.AttributeValueMemberS{Value: msgID},
				"trace_id":   &types.AttributeValueMemberS{Value: traceID},
				"status":     &types.AttributeValueMemberS{Value: "ACCEPTED"},
				"version":    &types.AttributeValueMemberN{Value: "1"},
				"attempts":   &types.AttributeValueMemberN{Value: "0"},
				"spam_score": &types.AttributeValueMemberS{Value: "pending"},
				"updated_at": &types.AttributeValueMemberS{Value: now},
			},
			ConditionExpression: aws.String("attribute_not_exists(message_id)"),
		})
		if err != nil {
			var condErr *types.ConditionalCheckFailedException
			if errors.As(err, &condErr) {
				reqTotal.WithLabelValues("200_duplicate").Inc()
				reqDuration.Observe(time.Since(start).Seconds())
				c.JSON(http.StatusOK, gin.H{
					"message_id": msgID,
					"status":     "ALREADY_ACCEPTED",
					"duplicate":  true,
				})
				return
			}
			log.Printf("dynamodb PutItem error: %v", err)
			reqTotal.WithLabelValues("500").Inc()
			c.JSON(http.StatusInternalServerError, gin.H{"error": "failed to persist message state"})
			return
		}

		// 2. Publish message to SQS
		payload, _ := json.Marshal(QueueMessage{
			MessageID: msgID,
			TraceID:   traceID,
			From:      req.From,
			To:        req.To,
			Subject:   req.Subject,
			Body:      req.Body,
		})

		_, err = sqsClient.SendMessage(c.Request.Context(), &sqs.SendMessageInput{
			QueueUrl:    aws.String(queueURL),
			MessageBody: aws.String(string(payload)),
			MessageAttributes: map[string]sqstypes.MessageAttributeValue{
				"trace_id": {
					DataType:    aws.String("String"),
					StringValue: aws.String(traceID),
				},
			},
		})
		if err != nil {
			log.Printf("sqs SendMessage error: %v", err)
			reqTotal.WithLabelValues("503").Inc()
			c.JSON(http.StatusServiceUnavailable, gin.H{"error": "queue unavailable"})
			return
		}

		reqTotal.WithLabelValues("202").Inc()
		reqDuration.Observe(time.Since(start).Seconds())
		c.JSON(http.StatusAccepted, gin.H{
			"message_id": msgID,
			"trace_id":   traceID,
			"status":     "ACCEPTED",
		})
	})
	
	// POST /v1/messages/sync — Synchronous direct delivery (Experiment 2 baseline)
	r.POST("/v1/messages/sync", func(c *gin.Context) {
		start := time.Now()
		var req MailRequest
		if err := c.ShouldBindJSON(&req); err != nil {
			reqTotal.WithLabelValues("sync_400").Inc()
			c.JSON(http.StatusBadRequest, gin.H{"error": err.Error()})
			return
		}

		msgID := c.GetHeader("Idempotency-Key")
		if msgID == "" {
			msgID = uuid.NewString()
		}
		traceID := c.GetHeader("X-Trace-Id")
		if traceID == "" {
			traceID = uuid.NewString()
		}
		now := time.Now().UTC().Format(time.RFC3339Nano)

		// 1. Persist initial ACCEPTED state in DynamoDB
		_, err := ddb.PutItem(c.Request.Context(), &dynamodb.PutItemInput{
			TableName: aws.String(tableName),
			Item: map[string]types.AttributeValue{
				"message_id": &types.AttributeValueMemberS{Value: msgID},
				"trace_id":   &types.AttributeValueMemberS{Value: traceID},
				"status":     &types.AttributeValueMemberS{Value: "ACCEPTED"},
				"version":    &types.AttributeValueMemberN{Value: "1"},
				"attempts":   &types.AttributeValueMemberN{Value: "0"},
				"spam_score": &types.AttributeValueMemberS{Value: "sync_bypassed"},
				"updated_at": &types.AttributeValueMemberS{Value: now},
			},
			ConditionExpression: aws.String("attribute_not_exists(message_id)"),
		})
		if err != nil {
			var condErr *types.ConditionalCheckFailedException
			if errors.As(err, &condErr) {
				reqTotal.WithLabelValues("sync_200_duplicate").Inc()
				c.JSON(http.StatusOK, gin.H{"message_id": msgID, "status": "ALREADY_ACCEPTED", "duplicate": true})
				return
			}
			reqTotal.WithLabelValues("sync_500").Inc()
			c.JSON(http.StatusInternalServerError, gin.H{"error": "failed to persist state"})
			return
		}

		// 2. Synchronously call downstream mock-smtp (blocks caller until delivery completes)
		deliverBody, _ := json.Marshal(map[string]string{
			"message_id": msgID,
			"to":         req.To,
		})
		resp, err := syncClient.Post(mockSinkURL+"/deliver", "application/json", bytes.NewReader(deliverBody))
		if err != nil || resp.StatusCode >= 300 {
			if resp != nil {
				resp.Body.Close()
			}
			reqTotal.WithLabelValues("sync_502").Inc()
			syncReqDuration.Observe(time.Since(start).Seconds())
			c.JSON(http.StatusBadGateway, gin.H{"message_id": msgID, "error": "downstream delivery failed"})
			return
		}
		resp.Body.Close()

		// 3. Mark DELIVERED in DynamoDB
		ddb.UpdateItem(context.Background(), &dynamodb.UpdateItemInput{
			TableName: aws.String(tableName),
			Key: map[string]types.AttributeValue{
				"message_id": &types.AttributeValueMemberS{Value: msgID},
			},
			UpdateExpression: aws.String("SET #s = :st, #v = :two, attempts = :one, updated_at = :ts"),
			ExpressionAttributeNames: map[string]string{
				"#s": "status",
				"#v": "version",
			},
			ExpressionAttributeValues: map[string]types.AttributeValue{
				":st":  &types.AttributeValueMemberS{Value: "DELIVERED"},
				":two": &types.AttributeValueMemberN{Value: "2"},
				":one": &types.AttributeValueMemberN{Value: "1"},
				":ts":  &types.AttributeValueMemberS{Value: time.Now().UTC().Format(time.RFC3339Nano)},
			},
		})

		reqTotal.WithLabelValues("sync_200").Inc()
		syncReqDuration.Observe(time.Since(start).Seconds())
		c.JSON(http.StatusOK, gin.H{
			"message_id": msgID,
			"trace_id":   traceID,
			"status":     "DELIVERED",
		})
	})

	// GET /v1/messages/:id — Inspect causal delivery state
	r.GET("/v1/messages/:id", func(c *gin.Context) {
		msgID := c.Param("id")
		out, err := ddb.GetItem(c.Request.Context(), &dynamodb.GetItemInput{
			TableName: aws.String(tableName),
			Key: map[string]types.AttributeValue{
				"message_id": &types.AttributeValueMemberS{Value: msgID},
			},
		})
		if err != nil {
			c.JSON(http.StatusInternalServerError, gin.H{"error": err.Error()})
			return
		}
		if out.Item == nil {
			c.JSON(http.StatusNotFound, gin.H{"error": "message not found"})
			return
		}

		getStr := func(k string) string {
			if v, ok := out.Item[k].(*types.AttributeValueMemberS); ok {
				return v.Value
			}
			return ""
		}
		getInt := func(k string) int {
			if v, ok := out.Item[k].(*types.AttributeValueMemberN); ok {
				n, _ := strconv.Atoi(v.Value)
				return n
			}
			return 0
		}

		c.JSON(http.StatusOK, gin.H{
			"message_id": getStr("message_id"),
			"trace_id":   getStr("trace_id"),
			"status":     getStr("status"),
			"version":    getInt("version"),
			"attempts":   getInt("attempts"),
			"spam_score": getStr("spam_score"),
			"updated_at": getStr("updated_at"),
		})
	})

	log.Printf("edge-ingestion listening on :%s (queue=%s, table=%s)", port, queueURL, tableName)
	if err := r.Run(":" + port); err != nil {
		log.Fatal(err)
	}
}