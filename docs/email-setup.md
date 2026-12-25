# Setting up email

The app can email winners itself, through an ordinary mail account. Two emails
exist:

- **Digital prize**: sent when a digital prize is drawn, with the code and the
  link.
- **Come to the booth**: sent when you tap **Email winner** for someone who
  isn't there to collect a physical prize, with a time to come by.

Without a mail account the app still works: codes show on the booth page for
you to hand out. If you use [Drip](drip-setup.md), it can email digital prizes
instead. The follow-up after a conference is always yours or Drip's to send.

## 1. Get the account's details

You need the server name, a username, a password and the address to send from.
Look for "SMTP" in your mail provider's help pages.

**An ordinary mailbox may refuse prize emails.** To a spam filter, a prize, a
code and a link look like a scam. In December 2026 one provider refused the
digital prize email as phishing, and being flagged again and again can get a
mailbox restricted. Before a real conference, send yourself a test (step 3). If
it's refused, stop testing with that account and use a service made for sending
from apps. Read its rules on giveaways first, and describe these emails when
you ask for approval.

| Provider | `CD_MAIL_HOST` | `CD_MAIL_SECURITY` | Password |
|---|---|---|---|
| Gmail, Google Workspace | `smtp.gmail.com` | `starttls` | [An app password](https://support.google.com/accounts/answer/185833) |
| Fastmail | `smtp.fastmail.com` | `ssl` | [An app password](https://www.fastmail.help/hc/en-us/articles/360058752854) |

**App passwords.** Many providers refuse your normal password here. An app
password is a separate one that you can remove without changing your own.
Google offers them only with 2-Step Verification on, and a work or school
account may not have them at all. Changing your Google password cancels them,
so make a new one afterward.

**Daily limits.** One winner is one email, so a drawing rarely comes near a
limit, but the account's other mail counts too. Google allows
[500 emails a day](https://support.google.com/mail/answer/22839) from a
personal Gmail account and
[2,000 from a Workspace account](https://support.google.com/a/answer/166852)
(500 during a trial).

## 2. Put them in `.env`

In the checkout you deploy from:

```sh
CD_MAIL_HOST='smtp.gmail.com'
CD_MAIL_USERNAME='you@example.com'
CD_MAIL_PASSWORD='your-app-password'
CD_MAIL_FROM='Your Company <you@example.com>'
```

| Variable | Default | What it is |
|---|---|---|
| `CD_MAIL_HOST` | none | The mail server's name. Required. |
| `CD_MAIL_FROM` | none | The address winners see, with or without a name. Required. Use one the account may send from; replies go there. |
| `CD_MAIL_USERNAME`, `CD_MAIL_PASSWORD` | none | Set both, or neither if the server needs no sign-in. |
| `CD_MAIL_SECURITY` | `starttls` | `starttls` or `ssl`. The app never sends unencrypted. |
| `CD_MAIL_PORT` | 587, or 465 with `ssl` | Only if your provider uses another port. |

Keep the single quotes: without them, a `#` can cut a password short. A value
with a backslash can't be copied; pick another password.

Then run `up.sh` as for any upgrade. It carries the settings to the server,
never printing them. If one is missing or malformed, the upgrade stops and
names it, and the running app is left alone. A setting you delete from your
`.env` stays on the server until you
[remove it there](server-setup.md#changing-a-setting-on-the-server).

## 3. Test it

On the conference's booth page, tap **Send me a test email**. Both emails go to
your own account's address, with sample values, and the result appears within
a minute or so. You can do this before choosing who emails the winners.

| It says | Try |
|---|---|
| The mail server rejected the username or password | An app password; the full address as the username. |
| The mail server can't be reached | The server name and port, then "Blocked ports" below. |
| A secure connection couldn't be made | `ssl` with port 465, or `starttls` with 587; the exact server name. |
| The mail server refused the message or its recipient | Look up the code it shows. Code 550 5.7.1 usually means a spam filter or a rule of the provider; see step 1. |
| The mail worker may not be running | `systemctl status conference-drawing-drip` on the server. That one worker sends email too. |

**Blocked ports.** Some hosting companies block outgoing email.
DigitalOcean [blocks ports 25, 465 and 587](https://docs.digitalocean.com/support/why-is-smtp-blocked/)
on droplets by default. To see whether yours can connect, run this on the
server; no output and a quick return mean it can:

```sh
timeout 6 bash -c '</dev/tcp/smtp.gmail.com/587'
```

If it is blocked, ask your host, or use a mail service that also accepts
another port, such as 2525, and set `CD_MAIL_PORT`.

## 4. Choose it for a conference

In the admin, set the conference's **Who emails the winners** to **This app**.
You can also replace the wording of both emails there; see the
[admin guide](admin-guide.md#language-wording-and-email).

## What "Sent" means

**Sent** means the mail server accepted the email. It can still land in a spam
folder, or bounce back to the sending address, so watch that inbox during a
conference. If a winner says nothing arrived, the prize's code is in the CSV
export.

When the mail server refuses or can't be reached, the app tries again by
itself, waiting longer each time. Meanwhile the booth page says why, and shows a
digital winner's code so you can hand it over. If it's something you can fix,
such as a wrong password, fix it and tap **Retry failed** on the conference's
booth page to send at once.

The app keeps no copy of the emails, but the mail account may keep one in its
Sent folder. Deleting a conference's entrants doesn't touch that folder.
