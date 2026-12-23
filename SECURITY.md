# Security Policy

## Supported Versions

Security fixes are provided for the latest released minor version and the `main` branch. Older releases may require upgrading to receive fixes.

## Reporting a Vulnerability

**Please do not open public GitHub Issues, Discussions, or PRs for security vulnerabilities.**

Use GitHub's private [Security Advisories](https://docs.github.com/en/code-security/security-advisories/guidance-on-reporting-and-writing-information-about-vulnerabilities/privately-reporting-a-security-vulnerability) ("Report a vulnerability" under the repository **Security** tab) to report:
- credential/API-key leaks or local data exposure;
- authentication/authorization or CORS bypasses in the local gateway/API;
- command/tool execution or sandbox escape issues;
- supply-chain or release/signing verification problems;
- denial-of-service or resource-exhaustion issues reachable from untrusted input.

If Security Advisories are unavailable, contact the maintainers privately via the contact method listed on their GitHub profile — do not include exploit details in a public issue.

### What to include

- Affected version/commit and platform;
- A clear description of the impact and attack preconditions;
- Minimal reproduction steps or proof-of-concept (redact real secrets, tokens, and private paths);
- Suggested fix/mitigation if known.

### What to expect

- Initial acknowledgement target: within 3–5 business days;
- We will investigate, keep you informed, and coordinate disclosure timing with you;
- Confirmed issues will be fixed and credited in release notes unless you prefer to remain anonymous;
- Please do not access, modify, or exfiltrate data that is not yours while testing.

## Safe Harbor & Out of Scope

Good-faith research that respects user privacy and avoids service disruption is welcome. Out of scope: social engineering, physical attacks, reports requiring a compromised local machine/account, or issues in third-party providers/agents (report those upstream). This project is maintained by volunteers; no bounty program is promised.

## Security Best Practices for Users

- Never commit real API keys, subscription tokens, or private keys; keep secrets in local configuration or environment variables.
- Review [docs/privacy.md](docs/privacy.md) for local data/key storage boundaries and self-host exposure notes.
- Only expose the local Gateway/API/Compose stack to trusted networks; add authentication/TLS/reverse-proxy controls before LAN/public exposure.
- Verify release `.sha256` checksums and treat `unsigned-preview` builds accordingly; see [release/README.md](release/README.md).
