# Brakastølen – nettside

Django website for Brakastølen (Tranberg Utvikling AS): hyttetomter og hytter på Vaset i Valdres.
Client research, page map and open questions: `CLIENT-BRIEF.md`.

## Run locally

```bash
python -m venv .venv
.venv\Scripts\activate            # Windows  (macOS/Linux: source .venv/bin/activate)
pip install -r requirements.txt
cp .env.example .env              # then set DEBUG=True and ALLOW_INDEXING=False in .env
python manage.py migrate
python manage.py seed_site        # plots, costs, FINN ad, zoning map and news from the old site
python manage.py createsuperuser  # tick "staff" – this is the dashboard login
python manage.py runserver
```

Site: http://127.0.0.1:8000/ · Dashboard: http://127.0.0.1:8000/dashboard/

## Checks

```bash
python manage.py test
python manage.py check --deploy   # with production values in .env
```

## Styles

SCSS is compiled next to each file and the `.css` is committed (no build step on the server):

```bash
sass --style=expanded static/scss/global/global.scss:static/scss/global/global.css   # etc.
```

## Images

`python manage.py optimize_images` shrinks new photos in `static/images/` (originals go to `originals/`).
Hero photos: drop files into `static/images/hero/` – they are picked up in name order.

## Deploy (Ubuntu: nginx → gunicorn → Django, SQLite)

The site runs on SQLite in production (fine for a site this size; switching to PostgreSQL later
is only `DB_*` in `.env` plus moving the data). Paths below assume `/srv/brakastolen` and a user
`brakastolen` – change them if your server is set up differently.

### 1. Server packages and folders

```bash
sudo apt update && sudo apt install -y python3.12 python3.12-venv git git-lfs nginx certbot python3-certbot-nginx sqlite3
sudo adduser --system --group --home /srv/brakastolen brakastolen
sudo mkdir -p /srv/brakastolen/data /srv/brakastolen/backups
sudo chown -R brakastolen:brakastolen /srv/brakastolen
sudo -u brakastolen git clone https://github.com/bogdantro/brakastolen.git /srv/brakastolen/app
cd /srv/brakastolen/app
sudo -u brakastolen git lfs install --local && sudo -u brakastolen git lfs pull   # the photos
sudo -u brakastolen python3.12 -m venv .venv
sudo -u brakastolen .venv/bin/pip install -r requirements.txt
```

### 2. `.env` (in `/srv/brakastolen/app`, never in git)

Copy `.env.example` to `.env` and set at least:

```bash
DEBUG=False
SECRET_KEY=            # python3 -c "import secrets; print(secrets.token_urlsafe(64))"
ALLOWED_HOSTS=www.brakastolen.no,brakastolen.no,www.xn--brakastlen-6cb.no,xn--brakastlen-6cb.no
SITE_URL=https://www.brakastolen.no
ALLOW_INDEXING=True    # False on a test domain
SQLITE_PATH=/srv/brakastolen/data/db.sqlite3
SECURE_HSTS_SECONDS=3600   # the first days live; raise to 31536000 when all is well
RATE_LIMIT_CACHE_DIR=/srv/brakastolen/data/ratelimit   # contact-form count, shared by the gunicorn workers
```

`chmod 600 .env` so only the site's user can read it.

### 3. First time: database, files, content, login

```bash
cd /srv/brakastolen/app
sudo -u brakastolen .venv/bin/python manage.py migrate
sudo -u brakastolen .venv/bin/python manage.py collectstatic --noinput
sudo -u brakastolen .venv/bin/python manage.py seed_site           # plots, costs, FINN ad, zoning map, news
sudo -u brakastolen .venv/bin/python manage.py createsuperuser     # tick "staff" – the dashboard login
sudo -u brakastolen .venv/bin/python manage.py check --deploy      # only "SECURE_HSTS_PRELOAD" may remain
```

`collectstatic` copies `static/` into `staticfiles/` with a content hash in every file name, so
browsers can cache CSS, JS and images for a year. The site also works without it (files are then
served straight from `static/`, and the log says which ones once), but run it after every update.

`seed_site` runs `seed_plots`, `seed_field_info`, `seed_blog` and `seed_local_news`. Each only adds what is missing,
so running it again never overwrites what the client has changed in the dashboard.

### 4. gunicorn as a service – `/etc/systemd/system/brakastolen.service`

```ini
[Unit]
Description=Brakastølen (gunicorn)
After=network.target

[Service]
User=brakastolen
Group=brakastolen
WorkingDirectory=/srv/brakastolen/app
ExecStart=/srv/brakastolen/app/.venv/bin/gunicorn config.wsgi --bind 127.0.0.1:8000 --workers 3 --timeout 60
Restart=always

[Install]
WantedBy=multi-user.target
```

```bash
sudo systemctl daemon-reload && sudo systemctl enable --now brakastolen
```

### 5. nginx – `/etc/nginx/sites-available/brakastolen`

The site answers on **one** address, `https://www.brakastolen.no` (the same as `SITE_URL`). The other three
names – brakastolen.no and the two ø-addresses, brakastølen.no (`xn--brakastlen-6cb.no`) with and without www –
and plain `http://` get one permanent (301) redirect there, so Google sees a single copy of every page
instead of four.

**First time only – the certificate.** Point the four domains' DNS (A records) at the server, then get the
certificates while nginx still serves only port 80 (a minimal block that answers the check):

```bash
sudo mkdir -p /var/www/certbot
printf 'server { listen 80; server_name www.brakastolen.no brakastolen.no www.xn--brakastlen-6cb.no xn--brakastlen-6cb.no;\n  location /.well-known/acme-challenge/ { root /var/www/certbot; } }\n' | sudo tee /etc/nginx/sites-available/brakastolen
sudo ln -s /etc/nginx/sites-available/brakastolen /etc/nginx/sites-enabled/
sudo nginx -t && sudo systemctl reload nginx
sudo certbot certonly --webroot -w /var/www/certbot --cert-name brakastolen.no -d brakastolen.no -d www.brakastolen.no
sudo certbot certonly --webroot -w /var/www/certbot --cert-name xn--brakastlen-6cb.no -d xn--brakastlen-6cb.no -d www.xn--brakastlen-6cb.no
```

Then replace the file with the full configuration:

```nginx
# Plain http, on every name: one redirect to the real address.
# The certificate check stays on http, so `certbot renew` keeps working.
server {
    listen 80;
    server_name www.brakastolen.no brakastolen.no www.xn--brakastlen-6cb.no xn--brakastlen-6cb.no;

    location /.well-known/acme-challenge/ { root /var/www/certbot; }
    location / { return 301 https://www.brakastolen.no$request_uri; }
}

# https on the other three names: one redirect to the real address. Two blocks, because the
# ø-names have their own certificate – with the wrong one, the browser shows a security warning.
server {
    listen 443 ssl http2;
    server_name brakastolen.no;
    ssl_certificate     /etc/letsencrypt/live/brakastolen.no/fullchain.pem;
    ssl_certificate_key /etc/letsencrypt/live/brakastolen.no/privkey.pem;

    return 301 https://www.brakastolen.no$request_uri;
}

server {
    listen 443 ssl http2;
    server_name xn--brakastlen-6cb.no www.xn--brakastlen-6cb.no;
    ssl_certificate     /etc/letsencrypt/live/xn--brakastlen-6cb.no/fullchain.pem;
    ssl_certificate_key /etc/letsencrypt/live/xn--brakastlen-6cb.no/privkey.pem;

    return 301 https://www.brakastolen.no$request_uri;
}

# The site itself
server {
    listen 443 ssl http2;
    server_name www.brakastolen.no;
    ssl_certificate     /etc/letsencrypt/live/brakastolen.no/fullchain.pem;
    ssl_certificate_key /etc/letsencrypt/live/brakastolen.no/privkey.pem;
    client_max_body_size 20m;   # documents and photos uploaded in the dashboard

    # Uploads are served by nginx itself – Django doesn't when DEBUG=False
    location /media/ { alias /srv/brakastolen/app/media/; expires 30d; }

    location / {
        proxy_pass http://127.0.0.1:8000;
        proxy_set_header Host $host;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
    }
}
```

```bash
sudo nginx -t && sudo systemctl reload nginx
curl -sI http://brakastolen.no/tomter/ | grep -i location     # -> https://www.brakastolen.no/tomter/
```

Check every name, with and without https – each line should end in `https://www.brakastolen.no/tomter/`:

```bash
for host in http://www.brakastolen.no {http,https}://{brakastolen.no,xn--brakastlen-6cb.no,www.xn--brakastlen-6cb.no}; do
  echo "$host -> $(curl -sI $host/tomter/ | grep -i '^location')"; done
```

**The live server (checked 17.12.2026)** already has these two certificates, so skip the certbot step. Before you change
the file, copy it (`sudo cp /etc/nginx/sites-available/brakastolen ~/nginx-before.conf`) and run `sudo certbot certificates`:
if the folders under `/etc/letsencrypt/live/` have other names, use those in the `ssl_certificate` lines. Keep the paths the
file has today for `proxy_pass` and `/media/` too. Set `SITE_URL=https://www.brakastolen.no` in `.env` in the same go, and
restart gunicorn. Then `sudo certbot renew --dry-run` shows that the certificates can still be renewed.

(nginx 1.25 or newer: `listen 443 ssl;` and a line `http2 on;` instead of `listen 443 ssl http2;`.)

Static files (`/static/`) are served by WhiteNoise with content-hashed names and year-long caching – nothing to set up.

### 6. Every update

```bash
cd /srv/brakastolen/app
sudo -u brakastolen git pull && sudo -u brakastolen git lfs pull
sudo -u brakastolen .venv/bin/pip install -r requirements.txt
sudo -u brakastolen .venv/bin/python manage.py migrate
sudo -u brakastolen .venv/bin/python manage.py build_responsive_images   # WebP sizes of new photos; "Wrote 0" if none
sudo -u brakastolen .venv/bin/python manage.py collectstatic --noinput
sudo -u brakastolen .venv/bin/python manage.py check --deploy
sudo systemctl restart brakastolen
```

Once, with the update of 17.12.2026 (five news posts about prices, building, snow, hikes and roads/water/power):
`sudo -u brakastolen .venv/bin/python manage.py seed_local_news`. Run it once: posts that
exist are skipped, but one the client has deleted or given a new title would be published again.

### 7. Backups (the database and `media/` are not in git)

A nightly copy, kept for 30 days – `sudo crontab -u brakastolen -e`:

```cron
15 3 * * * sqlite3 /srv/brakastolen/data/db.sqlite3 ".backup '/srv/brakastolen/backups/db-$(date +\%F).sqlite3'" && tar -czf /srv/brakastolen/backups/media-$(date +\%F).tar.gz -C /srv/brakastolen/app media && find /srv/brakastolen/backups -mtime +30 -delete
```

`.backup` makes a consistent copy even while the site is running (a plain `cp` of a live SQLite
file can be broken). Copy the backups folder off the server now and then.

### 8. Cleaning old logs

Login attempts (IP addresses) older than 90 days and dashboard activity older than 24 months are
deleted by `manage.py prune_logs` – once a month, in the same crontab (`sudo crontab -u brakastolen -e`):

```cron
30 3 1 * * cd /srv/brakastolen/app && .venv/bin/python manage.py prune_logs
```

`python manage.py prune_logs --dry-run` shows how much would go, without deleting anything.
