# Copy tool: test results

26 December 2026, 18:11 IST, on GitHub, with the files of the commit that brought this text. Throwaway databases in Docker, made-up data, `tests/move/run.sh`. **216 of 216 checks good.** Later the same day: two more for the waves (`ONLY`) and eleven for a rehearsal in the real new databases, good with Postgres 16 and 17; the "Copy tool" run on `main` repeats all of them with all three.

| From | Into | Copy | Damage is noticed | Users and rights | While people work, all at once, and in parts |
|---|---|---|---|---|---|
| Postgres 16 | 18 | 26 of 26 | 17 of 17 | 13 of 13 | 16 of 16 |
| Postgres 17 | 18 | 26 of 26 | 17 of 17 | 13 of 13 | 16 of 16 |
| Postgres 18 | 18 | 26 of 26 | 17 of 17 | 13 of 13 | 16 of 16 |

`tests/move/test_fetch.py`: fetching a file over a link that breaks, runs out or gives other bytes. 10 of 10.

**Two mistakes of ours that came to light on 26 December, both put right:**
- "Is anybody still connected?" said nobody to a normal database user, although somebody was. Postgres hides from them what kind of connection it is. Found by the AWS manager.
- "Did anybody write since the copy?" said no when the old database didn't answer and the copy held no number to compare with.

The new server only imitates RDS: its main user is no superuser. **Not tested here:** RDS itself, encrypted connections, real data, and how long large databases take.
