# Lab acceptance checklist

Status: **Not executed**. Fill this in locally as tests are performed. Use sanitized evidence only.

## Environment

| Item | Recorded value |
| --- | --- |
| Test date | |
| Tester | |
| Ubuntu release (both servers) | |
| ClickHouse version | |
| Nginx version | |
| Vector version | |
| Grafana / ClickHouse plugin versions | |
| Repository commit | |

## Test cases

| ID | Test | Pass criteria | Status / evidence |
| --- | --- | --- | --- |
| CH-01 | Install & local SQL | Service active, SELECT 1 succeeds | Not run |
| CH-02 | Private listeners | Only intended IPs/ports, unauthorized sources denied | Not run |
| CH-03 | Schema | 25 columns, MergeTree, daily partitions, 90-day TTL | Not run |
| CH-04 | Remote HTTP insert | Synthetic request ID visible in DB | Not run |
| CH-05 | Writer negative SELECT | Access denied | Not run |
| NG-01 | Nginx validation | nginx -t succeeds; existing S3 endpoint works | Not run |
| NG-02 | JSON output | Valid JSON, expected fields and matching status | Not run |
| NG-03 | Sensitive query exclusion | Test marker absent from URI/log line | Not run |
| NG-04 | Rotation and permissions | Active and rotated logs readable by Vector | Not run |
| VE-01 | Configuration validation | Syntax and runtime validation succeed | Not run |
| VE-02 | Service startup | Active; no repeated sink or parse errors | Not run |
| E2E-01 | Request correlation | Exact ID, URI, status and upstream fields match | Not run |
| E2E-02 | Timestamp & ingest delay | Correct UTC time and reasonable lag | Not run |
| GF-01 | Datasource | Save & test, SELECT 1 with timeout succeeds | Not run |
| GF-02 | Reader negative INSERT | Denied; no rows changed | Not run |
| GF-03 | Dashboard | All 17 panels execute without errors | Not run |
| GF-04 | Gateway and domain filters | Both dropdowns populate from logs; individual, multi-select and All choices filter every panel correctly | Not run |
| GF-05 | Request ID correlation | Exact ID match in Request trace (column filter) or Explore; verify S3 ID when provided | Not run |
| REC-01 | ClickHouse outage | Recorded IDs arrive after recovery | Not run |
| REC-02 | Vector restart | Logs generated while stopped arrive on restart | Not run |
| REC-03 | Rotation | IDs before/after rotation arrive | Not run |
| REC-04 | Invalid JSON | Routed to invalid-event file; valid logs continue | Not run |
| REC-05 | Duplicate check | Record duplicate/missing IDs and investigate | Not run |
| S3-01 | Additive migration | Existing rows intact; rerun SQL; 5 new columns | Not run |
| S3-02 | GeoIP2 | Fallback XX and correct country when enabled | Not run |
| S3-03 | Cache and bucket | HIT/MISS and correct path/virtual-host bucket | Not run |
| S3-04 | Access-key ID | Header/presigned ID only; no query/signature | Not run |
| OPS-01 | Disk & retention | Capacity checked; TTL verified | Not run |
| OPS-02 | Rollback plan | Backup and restoration steps reviewed | Not run |

## Sign-off

- [ ] All applicable tests pass, or exceptions are documented.
- [ ] No plaintext credentials or customer data in evidence.
- [ ] Firewall restrictions verified.
- [ ] Version and config deviations recorded for automation changes.
- [ ] Review TLS, monitoring, backup and retention before production.

## Issues and deviations

| Test ID | Symptom | Root cause | Fix | Retest |
| --- | --- | --- | --- | --- |
| | | | | |

## Next step

After manual validation, compare the final working configuration to the installer scripts on main. Do not run the automated installers on the already configured lab without reviewing password ownership, service overrides and existing schema. Prefer testing automated installation on fresh VMs.
