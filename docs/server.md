# Putting it on a server

This is for an Ubuntu or Debian server that's reachable from the internet, such as a small
cloud server. You need a domain or subdomain. Replace `calendar.example.com` with yours, and
`SERVER_IP` with the server's address.

## 1. Point the domain at the server

Where the domain is managed, add an **A record** with the server's IP address. If you add an
AAAA record too, it must be the same server's IPv6 address.

## 2. Get the code

On the server:

    git clone https://github.com/alyssa-adrenull/carpeinkem.git carpeinkem
    cd carpeinkem

## 3. Check the server first

    sudo ./deploy/check.sh calendar.example.com

This changes nothing. It shows whether a web server is already running, whether the domain
points here yet, and whether there's room. If you use a firewall, allow ports 80 and 443.

## 4. Install

    sudo ./deploy/install.sh calendar.example.com

- **No web server yet:** it also installs Caddy, which sets up HTTPS by itself.
- **A web server is already there:** its settings aren't touched. The installer prints what to
  run or add. For nginx you also need `sudo apt install certbot python3-certbot-nginx`.

It makes a password for the site and prints it at the end.

## 5. Set up the calendar

Open your site, sign in and go to **Screen**. Link your calendars, pick a template, and
choose the country for holidays (it starts as the United States).

## Other people

On the **People** page, make an invite link and send it to someone. They pick a user name and
password, and get a private calendar with their own linked calendars and screen. There's no
open sign-up. If they forget their password, make them a new password link on the same page. To let people do that for themselves, set up [email](#password-resets-by-email).

Anyone with an account can make a shared calendar on the **Shared** page and invite others by user name.
People decide for themselves whether to join.

You're keeping other people's private data at that point, so keep the server updated and backed up.

The site has **Terms**, **Privacy** and **Credits** pages that anyone can open. At the bottom of the People page, add your
name and a contact email for them. Then read them, since they speak for you. They describe the code as it comes and aren't
legal advice. If you change the code, or keep logs or backups in a way they don't mention, edit `terms.html` and
`privacy.html` in `carpeinkem/web`.

## Password resets by email

This is optional, and uses [Postmark](https://postmarkapp.com/), which needs an account. Without it, the site doesn't
mention email at all.

1. In Postmark, add your domain under **Sender Signatures**. It shows two DNS records, a TXT and a CNAME. Add both where
   the domain is managed, next to what's there. Leave the MX records alone, so mail you already get keeps arriving.
2. Once Postmark shows the domain as verified, copy the **Server API token** from your Postmark server's **API Tokens** tab.
3. On your server, run this. It asks for the token, sends you a test email, and saves the token only if that worked:

       sudo ./deploy/email.sh calendar.example.com

4. On the site's **Account** page, add your email address and type in the code it sends. Everyone else does the same for
   theirs, or adds it when they join. "Forgot password?" on the sign-in page only works for a confirmed address.

The token is kept in `/etc/carpeinkem.env`, which only root can read, and updates leave it there. Don't put it in the
repository. If you change the site's address, or the token, run the script again. To turn email off:
`sudo ./deploy/email.sh off`

A new Postmark account can only send to addresses on your own domain until Postmark approves it.

## Phone alerts

Nothing to set up. The server has to be able to reach the internet on port 443, which it already does for linked
calendars. The key it signs alerts with is in `accounts.db`, so if you restore a backup, phones keep working. If that
file is lost, everyone has to turn alerts on again.

## Later

- **Update:** `git pull`, then run step 4 again. Everyone's events, settings and passwords stay.
- **Forgot the owner's password,** and email isn't set up: this prints a new one. Use your own user name if you changed it from `owner`.

      cd /opt/carpeinkem/app
      sudo -u carpeinkem CARPEINKEM_DATA=/var/lib/carpeinkem ../venv/bin/python -m carpeinkem.accounts owner

- **Something's wrong:** `sudo journalctl -u carpeinkem -n 50`
- **Back up:** everything is in `/var/lib/carpeinkem`. It holds private calendar links and
  screen keys, so keep copies somewhere safe.
- **Remove:** `sudo systemctl disable --now carpeinkem`, then take its lines out of the web server's settings.
