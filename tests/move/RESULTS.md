# Copy tool: test results

26 December 2026, 07:53 IST, commit 0d2a590. Throwaway databases in Docker, made-up data, `tests/move/run.sh`. **144 of 144 checks good in 141 seconds.**

| From | Into | Copy | Damage is noticed | Users and rights | While people work, and all at once |
|---|---|---|---|---|---|
| Postgres 16 | 18 | 15 of 15 | 17 of 17 | 11 of 11 | 5 of 5 |
| Postgres 17 | 18 | 15 of 15 | 17 of 17 | 11 of 11 | 5 of 5 |
| Postgres 18 | 18 | 15 of 15 | 17 of 17 | 11 of 11 | 5 of 5 |

The new server only imitates RDS: its main user is no superuser. **Not tested here:** RDS itself, encrypted connections, real data, and how long large databases take.
