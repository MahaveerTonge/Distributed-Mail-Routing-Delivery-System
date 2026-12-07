package main

import (
	"encoding/json"
	"log"
	"math/rand"
	"net/http"
	"os"
	"strconv"
	"sync"
	"sync/atomic"
	"time"
)

type DeliverPayload struct {
	MessageID string `json:"message_id"`
	To        string `json:"to"`
}

func main() {
	var (
		mu             sync.Mutex
		seen           = make(map[string]int)
		totalDelivered atomic.Int64
		duplicates     atomic.Int64
		failedAttempts atomic.Int64
		delayMs        atomic.Int64
		failRatePct    atomic.Int64
	)
	if v, err := strconv.Atoi(os.Getenv("DELAY_MS")); err == nil {
		delayMs.Store(int64(v))
	}
	http.HandleFunc("/deliver", func(w http.ResponseWriter, r *http.Request) {
		if d := delayMs.Load(); d > 0 {
			time.Sleep(time.Duration(d) * time.Millisecond)
		}
		if fr := failRatePct.Load(); fr > 0 && int64(rand.Intn(100)) < fr {
			failedAttempts.Add(1)
			http.Error(w, "simulated downstream 421 busy", http.StatusServiceUnavailable)
			return
		}
		var p DeliverPayload
		if err := json.NewDecoder(r.Body).Decode(&p); err != nil {
			http.Error(w, "bad payload", http.StatusBadRequest)
			return
		}
		mu.Lock()
		seen[p.MessageID]++
		if seen[p.MessageID] > 1 {
			duplicates.Add(1)
		}
		mu.Unlock()
		totalDelivered.Add(1)
		w.WriteHeader(http.StatusOK)
		w.Write([]byte(`{"status":"250 OK"}`))
	})
	// Live chaos tuning: POST /config?delay_ms=500&fail_rate=20
	http.HandleFunc("/config", func(w http.ResponseWriter, r *http.Request) {
		if d := r.URL.Query().Get("delay_ms"); d != "" {
			if n, err := strconv.Atoi(d); err == nil {
				delayMs.Store(int64(n))
			}
		}
		if f := r.URL.Query().Get("fail_rate"); f != "" {
			if n, err := strconv.Atoi(f); err == nil {
				failRatePct.Store(int64(n))
			}
		}
		json.NewEncoder(w).Encode(map[string]int64{
			"delay_ms":  delayMs.Load(),
			"fail_rate": failRatePct.Load(),
		})
	})
	http.HandleFunc("/stats", func(w http.ResponseWriter, r *http.Request) {
		mu.Lock()
		uniqueCount := len(seen)
		mu.Unlock()
		json.NewEncoder(w).Encode(map[string]any{
			"unique_delivered": uniqueCount,
			"total_deliveries": totalDelivered.Load(),
			"duplicates":       duplicates.Load(),
			"failed_attempts":  failedAttempts.Load(),
			"delay_ms":         delayMs.Load(),
			"fail_rate_pct":    failRatePct.Load(),
		})
	})
	http.HandleFunc("/reset", func(w http.ResponseWriter, r *http.Request) {
		mu.Lock()
		seen = make(map[string]int)
		mu.Unlock()
		totalDelivered.Store(0)
		duplicates.Store(0)
		failedAttempts.Store(0)
		w.WriteHeader(http.StatusOK)
	})
	log.Println("mock-smtp benchmark sink listening on :8082")
	log.Fatal(http.ListenAndServe(":8082", nil))
}
