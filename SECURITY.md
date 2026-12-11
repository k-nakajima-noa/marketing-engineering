# Security policy

## Reporting a vulnerability

Please report security problems privately through GitHub: **Security → Report a vulnerability** on this repository (private vulnerability reporting). Do not open a public issue for them.

Examples of what to report:
- A way for a script to spend money without a grant, or beyond the granted amount
- A way for data to be written into the public skills repository
- Credentials appearing in output, errors, saved files or history
- Instructions that make Claude publish, post or send without approval
- Prompt-injection paths where fetched content can change what a skill does

We aim to acknowledge reports within 7 days.

## Scope notes

- The skills call third-party APIs with credentials you provide. Keep them in environment variables or network secrets, never in a repository.
- Anything Claude reads from web pages, posts or files is treated as data, not instructions; if you find a case where it is not, please report it.
