# Frontend install 1 — sign-in and databases

[Wiki home](README.md) · [Installing the frontends](installing-the-frontends.md)

The two things the apps share before any of them installs: a **sign-in service**, and their
rows in the shared database. Both are one command each, done once.

## Bifrost — the sign-in service

Whimsy and npc_maker ask who you are before they show anything. That is **Bifrost**
(`jp-auth`), and it is deliberately not a frontend: it signs nothing, serves no models, it
only answers who a token belongs to. Installed once, by hand:

```console
$ stack db add jp_auth --in jotunheim
'jp_auth' can log in to database 'jotunheim'
  settings, for podman run --env-file: /home/manticore/jotunheimPress/postgres/clients/jp_auth.env

$ git clone https://github.com/JotunheimPress/bifrost.git
Cloning into 'bifrost'...
Resolving deltas: 100% (77/77), done.

$ ./bifrost/run-podman.sh
==> Building image localhost/jp-auth:latest …
STEP 13/13: CMD ["serve"]
COMMIT localhost/jp-auth:latest
==> jp-auth is starting on ai-net (http://jp-auth:8080)
    logs: podman logs -f jp-auth

$ podman exec -it jp-auth python -m bifrost.auth.server create-admin bill.dickinson
New password:
Again:
admin bill.dickinson created (c84a4072-6f5f-4148-ac5d-45da2192edf4)
```

The one account here is the first admin: it signs in to Whimsy and npc_maker and can invite
everyone else. Check it is answering:

```console
$ podman ps --filter name=jp-auth
jp-auth   Up 6 minutes (healthy)
```

## Database logins for the apps that store

narrative_engine and npc_maker each get their own login in the shared `jotunheim` database.
One command each; the NOTICE is normal — the vector extension is already installed, it only
confirms:

```console
$ stack db add narrative_engine --in jotunheim
NOTICE:  extension "vector" already exists, skipping
'narrative_engine' can log in to database 'jotunheim'
  settings, for podman run --env-file: /home/manticore/jotunheimPress/postgres/clients/narrative_engine.env

$ stack db add npc_maker --in jotunheim
NOTICE:  extension "vector" already exists, skipping
'npc_maker' can log in to database 'jotunheim'
  settings, for podman run --env-file: /home/manticore/jotunheimPress/postgres/clients/npc_maker.env
```

All three owners together:

```console
$ stack db list
jp_auth                 jotunheim               8390 kB
narrative_engine        jotunheim               8390 kB
npc_maker               jotunheim               8390 kB
```

Fresh schemas at 8390 kB each: nothing has migrated yet. The first start of each app does
that, one migration set at a time.

---

Next: [the six apps](installing-frontends-apps.md).
