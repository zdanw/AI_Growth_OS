# Google Binding Resources Implementation Plan

> **For agentic workers:** TDD. Tasks below.

**Goal:** Data Sources can list and save GA4 property + GSC site onto the OAuth binding.

**Files:**
- `apps/api/app/services/google_binding.py` (new)
- `apps/api/app/schemas/google.py`
- `apps/api/app/api/routes_google.py`
- `apps/api/tests/test_google_binding_resources.py` (new)
- `apps/web/src/pages/DataSourcesPage.tsx`
- `apps/web/src/api/types.ts`
- locales

## Task 1: Backend list + put (TDD)

1. Write failing tests for GET resources + PUT binding (first fill; GA4 rotate)
2. Implement service + routes
3. `pytest tests/test_google_binding_resources.py` green

## Task 2: Frontend

1. Load resources when binding exists
2. Selects + save → PUT → refresh binding
3. i18n strings

## Task 3: Verify

- pytest oauth + binding tests pass
