# secrets/

Do **not** commit plaintext credentials here.

Recommended options:

1. Keep runtime secrets in local environment variables or OpenClaw config.
2. Use a secrets manager (1Password, Bitwarden Secrets, Vault).
3. If you must store in git, store only encrypted blobs (age/gpg/sops), never raw tokens.

## Suggested files (local-only)

- `secrets/local.env` (gitignored)
- `secrets/oauth-notes.md` (no actual tokens)

## Quick safety checklist

- Never commit OAuth access/refresh tokens
- Never commit API keys
- Rotate any key that was ever committed by mistake
- Use least-privilege scopes

## If a secret leaks

1. Revoke/rotate immediately
2. Remove from history (`git filter-repo` or equivalent)
3. Re-issue with narrower scopes
