# ForestGuard 1.5.4 — notification visibility and Intelligence page order
Date: 2026-12-29. Follow-up to the user's 1.5.3 interface screenshots.

- A new notification remains visible until explicitly dismissed or replaced by a newer notification. A notification already on screen is transferred to the modal's visible banner on opening a secondary window, and restored to the global notification after closing it. Errors have a distinct high-contrast color; both surfaces have close buttons. Existing authenticated event history logging is retained.
- Image upload and its AI result remain at the top with model outputs. Post-flight analysis follows immediately, across the page width. Weather context, regional environmental intelligence, environmental records, observation archive and analysis log are grouped below.
- All existing element IDs and handlers are retained; no AI model, aircraft control, camera protocol, credential storage, flight limits or data archive changes. No firmware or Lua update required.

Validation: 2 new regression tests (markup ordering and isolated JS notice behavior) passed; JS syntax check passed. Windows WebView visual verification remains pending; local Chromium unavailable. Previous 1.5.3 backend and safety qualification status unchanged. Update channel preserves 1.5.3 for rollback.
