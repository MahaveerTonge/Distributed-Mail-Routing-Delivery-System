package main

import (
	"strings"
	"sync"
	"time"
)

// Destination isolation: one slow or failing mail domain must not delay
// deliveries to healthy domains. Two course patterns, applied per domain:
//
//   - Bulkhead: at most maxInflight deliveries to the same domain at once,
//     so a slow domain can never hold every worker.
//   - Circuit breaker: after maxFailures consecutive failures the domain is
//     "open" for cooldown, and its messages are parked instead of attempted.
//
// Limits are per worker process (per ECS task), not global.

type GuardDecision int

const (
	GuardAllow GuardDecision = iota // deliver now
	GuardBusy                       // domain already has maxInflight deliveries running
	GuardOpen                       // domain breaker is open
)

func (d GuardDecision) String() string {
	switch d {
	case GuardAllow:
		return "allow"
	case GuardBusy:
		return "busy"
	case GuardOpen:
		return "open"
	}
	return "unknown"
}

type destState struct {
	inflight  int
	failures  int
	openUntil time.Time
}

type DestinationGuard struct {
	mu          sync.Mutex
	maxInflight int
	maxFailures int
	cooldown    time.Duration
	now         func() time.Time
	dests       map[string]*destState
}

func NewDestinationGuard(maxInflight, maxFailures int, cooldown time.Duration) *DestinationGuard {
	if maxInflight < 1 {
		maxInflight = 1
	}
	if maxFailures < 1 {
		maxFailures = 1
	}
	if cooldown <= 0 {
		cooldown = time.Second
	}
	return &DestinationGuard{
		maxInflight: maxInflight,
		maxFailures: maxFailures,
		cooldown:    cooldown,
		now:         time.Now,
		dests:       make(map[string]*destState),
	}
}

func (g *DestinationGuard) state(dest string) *destState {
	s, ok := g.dests[dest]
	if !ok {
		s = &destState{}
		g.dests[dest] = s
	}
	return s
}

// Acquire reserves a delivery slot for dest. Only GuardAllow reserves a slot;
// every GuardAllow must be followed by exactly one Release.
func (g *DestinationGuard) Acquire(dest string) GuardDecision {
	g.mu.Lock()
	defer g.mu.Unlock()
	s := g.state(dest)
	if g.now().Before(s.openUntil) {
		return GuardOpen
	}
	if s.inflight >= g.maxInflight {
		return GuardBusy
	}
	s.inflight++
	return GuardAllow
}

// Release frees the slot and records the outcome. It returns true when this
// failure opened the domain's breaker.
func (g *DestinationGuard) Release(dest string, success bool) bool {
	g.mu.Lock()
	defer g.mu.Unlock()
	s := g.state(dest)
	if s.inflight > 0 {
		s.inflight--
	}
	if success {
		s.failures = 0
		return false
	}
	s.failures++
	if s.failures >= g.maxFailures {
		s.openUntil = g.now().Add(g.cooldown)
		s.failures = 0
		return true
	}
	return false
}

// Inflight reports the running deliveries for dest (used by tests).
func (g *DestinationGuard) Inflight(dest string) int {
	g.mu.Lock()
	defer g.mu.Unlock()
	return g.state(dest).inflight
}

// destinationOf returns the lower-case domain of an email address.
func destinationOf(addr string) string {
	a := strings.ToLower(strings.TrimSpace(addr))
	if i := strings.LastIndex(a, "@"); i >= 0 && i < len(a)-1 {
		return a[i+1:]
	}
	if a == "" {
		return "unknown"
	}
	return a
}

// deferDelaySeconds is how long a parked message waits before it is retried:
// the breaker cooldown when the domain is open, a short pause when it is busy.
// SQS allows 0..900 seconds.
func deferDelaySeconds(d GuardDecision, cooldown, busyDelay time.Duration) int32 {
	wait := busyDelay
	if d == GuardOpen {
		wait = cooldown
	}
	secs := int32(wait / time.Second)
	if secs < 1 {
		secs = 1
	}
	if secs > 900 {
		secs = 900
	}
	return secs
}
