FROM python:3.13-slim

ENV PYTHONUNBUFFERED=1

# The bot runs unprivileged; db/ and logs/ are the only paths it writes to.
RUN useradd --system --uid 10001 --home-dir /tbotd --shell /usr/sbin/nologin tbotd

WORKDIR /tbotd

COPY requirements.txt ./
RUN pip install --root-user-action=ignore --no-cache-dir -r requirements.txt

COPY . .
RUN mkdir -p db logs && chown tbotd:tbotd db logs

USER tbotd

CMD [ "python", "./main.py" ]
