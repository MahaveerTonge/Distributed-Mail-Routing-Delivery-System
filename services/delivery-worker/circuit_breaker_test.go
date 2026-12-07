package main

import (
	"context"
	"testing"
	"time"
)

// The breaker allows calls until maxFailures consecutive failures, then rejects calls until resetTimeout passes.
func TestCircuitBreakerOpensAfterMaxFailures(t *testing.T) {
	cb := &CircuitBreaker{maxFailures: 3, resetTimeout: 50 * time.Millisecond}
	for i := 0; i < 2; i++ {
		cb.RecordFailure()
		if !cb.Allow() {
			t.Fatalf("breaker opened after %d failures, want 3", i+1)
		}
	}
	cb.RecordFailure()
	if cb.Allow() {
		t.Fatal("breaker should be open after 3 consecutive failures")
	}
	time.Sleep(60 * time.Millisecond)
	if !cb.Allow() {
		t.Fatal("breaker should close again after resetTimeout")
	}
}

// A success resets the failure count, so failures must be consecutive to open the breaker.
func TestCircuitBreakerSuccessResetsFailures(t *testing.T) {
	cb := &CircuitBreaker{maxFailures: 3, resetTimeout: time.Second}
	cb.RecordFailure()
	cb.RecordFailure()
	cb.RecordSuccess()
	cb.RecordFailure()
	cb.RecordFailure()
	if !cb.Allow() {
		t.Fatal("breaker opened although the failures were not consecutive")
	}
}

// With no classifier URL configured, classification is skipped without any network call.
func TestClassifyDisabledWithoutURL(t *testing.T) {
	score, priority := classifyMessage(context.Background(), nil, "", &CircuitBreaker{maxFailures: 1}, QueueMessage{})
	if score != "disabled" || priority != "standard" {
		t.Fatalf("got (%q, %q), want (\"disabled\", \"standard\")", score, priority)
	}
}
