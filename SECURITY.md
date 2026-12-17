# Security policy

PhoneDesk gives a phone control over a PC, so security problems matter a lot. Thank you for reporting them responsibly.

## Reporting a vulnerability

Please **do not open a public issue**. Use
[Report a vulnerability](https://github.com/Gaurav-Chaudhari-2003/phonedesk/security/advisories/new) on GitHub instead.


## How PhoneDesk protects the PC

- Every link carries a random secret key. Without it the server answers nothing useful.
- Every new phone has to be allowed on the PC (or on an already allowed phone) once, after comparing a 4-digit code.
- The link for any network uses HTTPS through Cloudflare or Tailscale. The same-Wi-Fi link is plain HTTP and should only
  be used on trusted networks.
- Downloads are limited to the files folder, never hidden files, and links that lead outside it are refused.
- View-only mode turns off all control, the terminal and your own buttons.

## Supported versions

Only the latest version on `main` gets fixes.
