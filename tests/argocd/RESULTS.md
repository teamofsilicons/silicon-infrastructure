# Release test: results

26 December 2026, GitHub run 51918518364. A throwaway cluster on GitHub with the real Argo CD, set up by our own `setup.sh`, the chart, the sample app, and the real
scripts that record a release. Seven apps at the same time, one for each way a release can go. **All 60 checks good.** The watch takes 2 minutes here, 15 in real life.

| What happens | Result |
|---|---|
| First release | Live, watched and green after 220 seconds |
| A good update | Green after 200 seconds. No visitor got a wrong answer. `migrate` was done before the first new copy |
| New copies never get ready | Red after 140 seconds. The old ones keep answering: 0 of 1,312 answers wrong. The old version is green again 120 seconds later |
| New copies crash | Red after 140 seconds, the old version is green again 100 seconds later. 8 of 1,170 answers wrong |
| New copies give error answers | Red after 80 seconds, the old version is green again 120 seconds later. **561 of 1,012 answers wrong, over 123 seconds** |
| `migrate` fails | Red after 100 seconds. No new copy ever started, 0 of 1,012 answers wrong |
| An app that must stop first (`stop_first`), new version broken | Red after 200 seconds. **56 of 728 answers wrong, over 165 seconds**, until the old version runs again. Nobody saw the broken one |
| A person goes back to an older version | Green after 240 seconds, 120 of them for watching it again |
| The watch's own pod is moved during a release | It starts again elsewhere, and the release turns green |
| Somebody changes a limit or deletes a service by hand | Put right after 3 and 7 seconds. Something that is only added isn't noticed and stays |
| An app moves, as in `FINAL-DEPLOYMENT.md` | Damaged old files are refused and nothing half-done stays. `release`, `again`, `start` and `pause` of `by_hand.py` work. The old data arrives once |
| Its pod fetches the old files over a link (run 51946533309, only these two parts) | The storage hangs up in the middle, and it goes on at the same byte. With other bytes than expected it keeps nothing and waits |
| The pod for the old databases, `move/pod.sh` (same run) | Fetches a copy, puts it in, proves 200,000 rows, opens the door to the database, reaches nothing else, and leaves nothing behind |

Most memory in use: application controller 206 MiB, applicationset controller 41, notifications 36, repo server 45, Redis 11, External Secrets 35.

**Mistakes of ours that this test found, all put right:** Argo CD's project `default` was missing, so nothing would have been installed. Argo CD could not see the
backends' pods, so no release would ever have turned green.

**Stand-ins here:** GitHub, AWS's secret store, and the count of error answers.
**Not tested here:** AWS itself, its load balancer and servers, a GitHub App's real key, and the 22 real apps going through Argo CD.
