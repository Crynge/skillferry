# Review checklist

1. **Correctness** — edge cases, error paths, off-by-ones, empty input.
2. **Security** — untrusted input, secrets in code or logs, injection.
3. **Tests** — does a test fail without this change? Is the failure path covered?
4. **Blast radius** — migrations, public APIs, anything hard to revert.
5. **Clarity** — names, dead code, comments that now lie.
