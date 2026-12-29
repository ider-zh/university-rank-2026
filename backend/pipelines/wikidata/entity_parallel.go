package main

import (
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"errors"
	"sync"
)

// Optional validators preserve the serial writer's exact entity order. Only
// validation/hashing is parallel: hashes are a sorted multiset, so completion
// order has no effect on a shard commitment. No shard is published before wait.
type entityAudit struct {
	wg     sync.WaitGroup
	mu     sync.Mutex
	hashes []string
	err    error
}
type entityTask struct {
	raw   []byte
	audit *entityAudit
}
type entityValidators struct {
	tasks    chan entityTask
	workers  sync.WaitGroup
	budget   *sync.Cond
	bytes    int64
	maxBytes int64
}

func newEntityValidators(workers int, maxBytes int64) *entityValidators {
	v := &entityValidators{tasks: make(chan entityTask, workers*2), maxBytes: maxBytes}
	v.budget = sync.NewCond(&sync.Mutex{})
	for i := 0; i < workers; i++ {
		v.workers.Add(1)
		go func() {
			defer v.workers.Done()
			for task := range v.tasks {
				var header struct {
					ID   string `json:"id"`
					Type string `json:"type"`
				}
				err := json.Unmarshal(task.raw, &header)
				if err == nil && (header.ID == "" || header.Type == "") {
					err = errors.New("missing entity identity")
				}
				var hash string
				if err == nil {
					h := sha256.Sum256(task.raw)
					hash = hex.EncodeToString(h[:])
				}
				task.audit.mu.Lock()
				if err != nil {
					if task.audit.err == nil {
						task.audit.err = err
					}
				} else {
					task.audit.hashes = append(task.audit.hashes, hash)
				}
				task.audit.mu.Unlock()
				v.budget.L.Lock()
				v.bytes -= int64(len(task.raw))
				v.budget.Broadcast()
				v.budget.L.Unlock()
				task.audit.wg.Done()
			}
		}()
	}
	return v
}
func (v *entityValidators) submit(a *entityAudit, raw []byte) {
	size := int64(len(raw))
	v.budget.L.Lock()
	// One object larger than the budget is allowed alone, avoiding a new token
	// size ceiling; its source bytes still have to pass normal JSON validation.
	for v.bytes > 0 && v.bytes+size > v.maxBytes {
		v.budget.Wait()
	}
	v.bytes += size
	v.budget.L.Unlock()
	a.wg.Add(1)
	v.tasks <- entityTask{raw: raw, audit: a}
}
func (a *entityAudit) wait() ([]string, error) { a.wg.Wait(); return a.hashes, a.err }
func (v *entityValidators) close()             { close(v.tasks); v.workers.Wait() }
