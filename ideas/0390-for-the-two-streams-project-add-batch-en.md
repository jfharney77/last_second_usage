---
id: 0390-for-the-two-streams-project-add-batch-en
dir:
goal:
status: done
attempts: 0
last_error:
created: 2026-06-24T22:41:00
completed: 2026-06-24T22:41:00
order: 390
---
For the two_streams project: Add batch endpoint error handling: catch httpx.TimeoutException/HTTPStatusError/ConnectError and raise HTTPException with clean JSON detail instead of raw 500 tracebacks

## History
000493 2026-06-24 22:41 [ok] For the two_streams project: Add batch endpoint error handling: catch httpx.TimeoutException/HTTPStatusError/ConnectError and raise HTTPException with clean JSON detail instead of raw 500 tracebacks -> masterloop (sonnet)
