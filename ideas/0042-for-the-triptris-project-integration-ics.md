---
id: 0042-for-the-triptris-project-integration-ics
dir:
goal:
status: done
attempts: 0
last_error:
created: 2026-06-17T14:55:00
completed: 2026-06-17T14:55:00
order: 42
---
For the triptris project: [Integration] ICS calendar + shareable JSON plan export from /api/plan — The plan endpoint returns a full packing plan with costs but only for in-app display. Add an export step turning the plan into a downloadable `.ics` file (a "Pack: bring X, buy Y" event anchored to the trip start date with the shopping list in the description) and a self-contained `plan.json`. Since geocoding and weather already produce dated trip data, the calendar event is essentially free and makes the plan portable into Google/Apple Calendar.

## History
000053 2026-06-17 14:55 [ok] For the triptris project: [Integration] ICS calendar + shareable JSON plan export from /api/plan — The plan endpoint returns a full packing plan with costs but only for in-app display. Add an export step turning the plan into a downloadable `.ics` file (a "Pack: bring X, buy Y" event anchored to the trip start date with the shopping list in the description) and a self-contained `plan.json`. Since geocoding and weather already produce dated trip data, the calendar event is essentially free and makes the plan portable into Google/Apple Calendar. -> in-place-direct
