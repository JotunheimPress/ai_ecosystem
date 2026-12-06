# My App: an Pantheon AI Ecosystem frontend template

The smallest frontend that follows every Pantheon AI Ecosystem convention: a manifest the stack discovers,
a start script that joins `ai-net`, a health endpoint, and text through Oracle with the engine's
capabilities checked first. How to start from it and what each part is for:
[`docs/wiki/frontend-template.md`](../../docs/wiki/frontend-template.md); the standard every frontend
meets (add, update, remove, folders, the database): [`docs/wiki/your-own-frontend.md`](../../docs/wiki/your-own-frontend.md).

```bash
cp -r ai-stack/templates/frontend my-app       # next to ai-stack, then rename (see the page)
stack my-app                                   # builds, starts, waits for /api/health
```
