Create one Google Calendar event per reminder below, on the primary calendar. Use only the two calendar tools.

For each reminder:
1. Call search_events with the query "daily-recap-id <id>". If an event whose description contains "daily-recap-id: <id>" already exists, skip it.
2. Otherwise call create_event with:
   - summary: "Reminder: <text>"
   - startTime: "<due>T08:00:00", endTime: "<due>T08:15:00" (no offset, no timeZone field)
   - description: "From Daily Recap.\ndaily-recap-id: <id>"
   - overrideReminders: [{"method": "popup", "minutes": 720}, {"method": "popup", "minutes": 0}]
   - visibility: "private", availability: "AVAILABILITY_FREE", notificationLevel: "NONE"

Reply with ONLY this JSON:
{"created": ["<id>", ...], "skipped": ["<id>", ...], "failed": ["<id>", ...]}
