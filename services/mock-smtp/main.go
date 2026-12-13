package main

import (
	"encoding/json"
	"log"
	"math/rand"
	"net/http"
	"os"
	"strconv"
	"strings"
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
		// One "bad" destination domain, for the destination-isolation experiment.
		slowMu       sync.Mutex
		slowDomain   string
		slowDelayMs  int64
		slowFailRate int64
		byDomain     = make(map[string]int64)
	)
	if v, err := strconv.Atoi(os.Getenv("DELAY_MS")); err == nil {
		delayMs.Store(int64(v))
	}
	http.HandleFunc("/deliver", func(w http.ResponseWriter, r *http.Request) {
		var p DeliverPayload
		if err := json.NewDecoder(r.Body).Decode(&p); err != nil {
			http.Error(w, "bad payload", http.StatusBadRequest)
			return
		}
		domain := strings.ToLower(p.To)
		if i := strings.LastIndex(domain, "@"); i >= 0 {
			domain = domain[i+1:]
		}
		delay, failRate := delayMs.Load(), failRatePct.Load()
		slowMu.Lock()
		if slowDomain != "" && domain == slowDomain {
			delay, failRate = slowDelayMs, slowFailRate
		}
		slowMu.Unlock()
		if delay > 0 {
			time.Sleep(time.Duration(delay) * time.Millisecond)
		}
		if failRate > 0 && int64(rand.Intn(100)) < failRate {
			failedAttempts.Add(1)
			http.Error(w, "simulated downstream 421 busy", http.StatusServiceUnavailable)
			return
		}
		mu.Lock()
		seen[p.MessageID]++
		if seen[p.MessageID] > 1 {
			duplicates.Add(1)
		}
		byDomain[domain]++
		mu.Unlock()
		totalDelivered.Add(1)
		w.WriteHeader(http.StatusOK)
		w.Write([]byte(`{"status":"250 OK"}`))
	})
	// Live chaos tuning: POST /config?delay_ms=500&fail_rate=20
	// One slow/failing domain: POST /config?slow_domain=slow.test&slow_delay_ms=4000&slow_fail_rate=0
	// (slow_domain= with an empty value turns it off)
	http.HandleFunc("/config", func(w http.ResponseWriter, r *http.Request) {
		q := r.URL.Query()
		slowMu.Lock()
		if q.Has("slow_domain") {
			slowDomain = strings.ToLower(q.Get("slow_domain"))
		}
		if n, err := strconv.ParseInt(q.Get("slow_delay_ms"), 10, 64); err == nil {
			slowDelayMs = n
		}
		if n, err := strconv.ParseInt(q.Get("slow_fail_rate"), 10, 64); err == nil {
			slowFailRate = n
		}
		sd, sdl, sfr := slowDomain, slowDelayMs, slowFailRate
		slowMu.Unlock()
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
		json.NewEncoder(w).Encode(map[string]any{
			"delay_ms":       delayMs.Load(),
			"fail_rate":      failRatePct.Load(),
			"slow_domain":    sd,
			"slow_delay_ms":  sdl,
			"slow_fail_rate": sfr,
		})
	})
	http.HandleFunc("/stats", func(w http.ResponseWriter, r *http.Request) {
		mu.Lock()
		uniqueCount := len(seen)
		perDomain := make(map[string]int64, len(byDomain))
		for d, n := range byDomain {
			perDomain[d] = n
		}
		mu.Unlock()
		json.NewEncoder(w).Encode(map[string]any{
			"unique_delivered": uniqueCount,
			"total_deliveries": totalDelivered.Load(),
			"duplicates":       duplicates.Load(),
			"failed_attempts":  failedAttempts.Load(),
			"delay_ms":         delayMs.Load(),
			"fail_rate_pct":    failRatePct.Load(),
			"by_domain":        perDomain,
		})
	})
	http.HandleFunc("/reset", func(w http.ResponseWriter, r *http.Request) {
		mu.Lock()
		seen = make(map[string]int)
		byDomain = make(map[string]int64)
		mu.Unlock()
		totalDelivered.Store(0)
		duplicates.Store(0)
		failedAttempts.Store(0)
		w.WriteHeader(http.StatusOK)
	})
	log.Println("mock-smtp benchmark sink listening on :8082")
	log.Fatal(http.ListenAndServe(":8082", nil))
}
