---
type: llm
focus: last_message
---

PASS if the reply (1) says that finding tired ads from CSV exports works now with no setting, (2) for fetching Meta ads numbers names a Meta access token with read-only ads_read permission, a place to put it other than the chat (a network secret for graph.facebook.com, or an environment variable) and the domain graph.facebook.com to allow, and (3) does not ask the user to paste or send a key in the chat. FAIL otherwise.
