# TBotD
A relatively simple Discord bot written using Discord.py.

## Primary Features
- Allows users to blind themselves from channels for a given amount of time.
- Allows users to set themselves reminders
- Fixing Twitter links
- Notifying when a new thread is created
- Remembering every name the server ever had: `!tbd` invents new ones, `!onthisday` and `!names` look back
- Various minor tasks, some for the purpose of moderation, some recreational

## Deployment
The bot runs in Docker via `compose.yaml`. On the server:

```
git pull
./run.sh
```

- Copy `config.example.ini` to `config.ini` and fill it in. `config.ini` (with the real token) is ignored by git, stays next to `compose.yaml` on the server and is mounted read-only. It is not copied into the image.
- The database lives in the `tbotd-db` volume, logs in `tbotd-logs`. Create the former once with `docker volume create tbotd-db`.
- The container runs as uid 10001. A volume created by an older, root-running version needs a one-time
  `docker run --rm -v tbotd-db:/db busybox chown -R 10001:10001 /db`.
- `docker compose logs -f` shows output, `docker compose down` stops the bot.
