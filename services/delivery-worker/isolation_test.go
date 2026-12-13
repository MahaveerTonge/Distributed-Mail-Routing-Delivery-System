package main

import (
	"sync"
	"testing"
	"time"
)

// fakeClock lets the tests move time forward without sleeping.
type fakeClock struct{ t time.Time }

func (c *fakeClock) now() time.Time          { return c.t }
func (c *fakeClock) advance(d time.Duration) { c.t = c.t.Add(d) }

func newTestGuard(maxInflight, maxFailures int, cooldown time.Duration) (*DestinationGuard, *fakeClock) {
	g := NewDestinationGuard(maxInflight, maxFailures, cooldown)
	clk := &fakeClock{t: time.Unix(1_700_000_000, 0)}
	g.now = clk.now
	return g, clk
}

// The bulkhead lets at most maxInflight deliveries run for one domain,
// and a full domain does not block other domains.
func TestBulkheadLimitsOneDomainOnly(t *testing.T) {
	g, _ := newTestGuard(2, 5, 10*time.Second)
	if g.Acquire("slow.test") != GuardAllow || g.Acquire("slow.test") != GuardAllow {
		t.Fatal("first two deliveries to slow.test should be allowed")
	}
	if got := g.Acquire("slow.test"); got != GuardBusy {
		t.Fatalf("third delivery to slow.test: got %v, want busy", got)
	}
	if got := g.Acquire("healthy.test"); got != GuardAllow {
		t.Fatalf("healthy.test must not be affected by slow.test: got %v", got)
	}
	g.Release("slow.test", true)
	if got := g.Acquire("slow.test"); got != GuardAllow {
		t.Fatalf("after a release slow.test should have a free slot: got %v", got)
	}
}

// The domain breaker opens after maxFailures consecutive failures and closes after the cooldown.
func TestDomainBreakerOpensAndCloses(t *testing.T) {
	g, clk := newTestGuard(10, 3, 15*time.Second)
	for i := 0; i < 2; i++ {
		g.Acquire("down.test")
		if g.Release("down.test", false) {
			t.Fatalf("breaker opened after %d failures, want 3", i+1)
		}
	}
	g.Acquire("down.test")
	if !g.Release("down.test", false) {
		t.Fatal("third consecutive failure should open the breaker")
	}
	if got := g.Acquire("down.test"); got != GuardOpen {
		t.Fatalf("got %v, want open", got)
	}
	if got := g.Acquire("healthy.test"); got != GuardAllow {
		t.Fatalf("an open breaker on down.test must not affect healthy.test: got %v", got)
	}
	clk.advance(15 * time.Second)
	if got := g.Acquire("down.test"); got != GuardAllow {
		t.Fatalf("after the cooldown the breaker should let a delivery through: got %v", got)
	}
}

// A success resets the failure count, so only consecutive failures open the breaker.
func TestDomainBreakerNeedsConsecutiveFailures(t *testing.T) {
	g, _ := newTestGuard(10, 3, time.Second)
	for _, ok := range []bool{false, false, true, false, false} {
		g.Acquire("flaky.test")
		if g.Release("flaky.test", ok) {
			t.Fatal("breaker opened although the failures were not consecutive")
		}
	}
	if got := g.Acquire("flaky.test"); got != GuardAllow {
		t.Fatalf("got %v, want allow", got)
	}
}

// Releasing more than acquired never makes the in-flight count negative.
func TestReleaseNeverGoesNegative(t *testing.T) {
	g, _ := newTestGuard(1, 5, time.Second)
	g.Release("x.test", true)
	if n := g.Inflight("x.test"); n != 0 {
		t.Fatalf("inflight = %d, want 0", n)
	}
	if got := g.Acquire("x.test"); got != GuardAllow {
		t.Fatalf("got %v, want allow", got)
	}
}

// Many goroutines competing for one domain never exceed the bulkhead limit.
func TestBulkheadUnderConcurrency(t *testing.T) {
	g := NewDestinationGuard(3, 100, time.Second)
	var mu sync.Mutex
	running, peak := 0, 0
	var wg sync.WaitGroup
	for i := 0; i < 200; i++ {
		wg.Add(1)
		go func() {
			defer wg.Done()
			if g.Acquire("busy.test") != GuardAllow {
				return
			}
			mu.Lock()
			running++
			if running > peak {
				peak = running
			}
			mu.Unlock()
			time.Sleep(time.Millisecond)
			mu.Lock()
			running--
			mu.Unlock()
			g.Release("busy.test", true)
		}()
	}
	wg.Wait()
	if peak > 3 {
		t.Fatalf("peak concurrent deliveries = %d, limit is 3", peak)
	}
	if n := g.Inflight("busy.test"); n != 0 {
		t.Fatalf("inflight after all releases = %d, want 0", n)
	}
}

func TestDestinationOf(t *testing.T) {
	cases := map[string]string{
		"Bob@Example.COM":    "example.com",
		"  a@slow.test  ":    "slow.test",
		"weird@name@host.io": "host.io",
		"no-at-sign":         "no-at-sign",
		"trailing@":          "trailing@",
		"":                   "unknown",
	}
	for in, want := range cases {
		if got := destinationOf(in); got != want {
			t.Errorf("destinationOf(%q) = %q, want %q", in, got, want)
		}
	}
}

func TestDeferDelaySeconds(t *testing.T) {
	if got := deferDelaySeconds(GuardOpen, 15*time.Second, 2*time.Second); got != 15 {
		t.Errorf("open: got %d, want 15", got)
	}
	if got := deferDelaySeconds(GuardBusy, 15*time.Second, 2*time.Second); got != 2 {
		t.Errorf("busy: got %d, want 2", got)
	}
	if got := deferDelaySeconds(GuardBusy, time.Second, 100*time.Millisecond); got != 1 {
		t.Errorf("minimum: got %d, want 1", got)
	}
	if got := deferDelaySeconds(GuardOpen, time.Hour, time.Second); got != 900 {
		t.Errorf("SQS maximum: got %d, want 900", got)
	}
}
