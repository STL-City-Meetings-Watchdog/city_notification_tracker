# city_notification_tracker

Before working on stl-topics, read stl-topics/AGENTS.md.
Before working on stl-meetings, check for and read stl-meetings/AGENTS.md - it may not yet exist. 
Before working on stl-permits, check for and read stl-permits/AGENTS.md - it may not yet exist. 
Before working on mo-permits, check for and read mo-permits/AGENTS.md - it may not yet exist. 

## Working agreements

- Do not commit. The maintainer reviews and commits all changes.
- Stay inside this git repository. Answer the question asked; if asked to look
  at a file or database, answer from that and offer further checks.
- The repository is public. Use made-up names and `@example.com` addresses in
  tests and docs.

## Deploys

These apply to all four applications (stl-meetings, stl-permits, mo-permits and
stl-topics). See `.github/workflows/`.

- Pushing a dev branch (`f<issue number>-*`) **deletes that environment's data**,
  then copies production's, if any, and removes the subscribers. Anything
  gathered in dev since the last push is lost. Restarting a container keeps it.
- Dev environments are removed after 2 days without a deploy
  (`dev-env-cleanup/`).
- Pushing `main` deploys production.
