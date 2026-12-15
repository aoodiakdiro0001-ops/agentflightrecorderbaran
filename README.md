# AgentFlightRecorderBaran - measure agent reliability, not vibes

**A local flight recorder for agent runs: wrap a command, log every attempt as JSONL, and get a Reliability Score, the silent-error rate and one self-contained HTML dashboard.**

```bash
python3 agentflightrecorder.py run -- python3 my_agent.py
python3 agentflightrecorder.py analyze runs.jsonl --html flight-report.html
python3 agentflightrecorder.py analyze runs.jsonl --json
python3 agentflightrecorder.py demo --html flight-report.html
```

Python 3.8+ standard library only. No account, no telemetry, no network.

## The problem it solves

"How do we measure reliable execution?" is usually answered with a feeling. The recorder answers with counts: attempts, successes, failures, security blocks, silent failures and time per tool. That is the evidence you show before calling an agent production-ready - and the table that tells you which step to fix first.

## What you get

- **`run -- <command>`** - a wrapper that measures duration, exit code and success, appends one JSONL record per attempt, and enforces a small safety blocklist **before executing**:
  - `rm -rf /`, disk wipes (`mkfs`, `dd of=/dev/...`)
  - download piped into a shell (`curl ... | sh`)
  - SSH private keys, `.env` access
  - `--dangerously-skip-permissions`
  Blocked attempts are recorded with `blocked: true` and are **not executed**.
- **`analyze <runs.jsonl>`** - reads logs from this tool or any agent that emits JSONL, with flexible aliases (`tool`/`tool_name`/`name`, `duration_ms`/`duration`, `status`/`ok`/`success`/`blocked`, `error`/`message`...).
- **Metrics that are defined, not vague**:
  - **Reliability Score %** = success / attempts (blocked counts as non-success but is reported separately).
  - **Silent error rate %** = failures with no error message / attempts - the dangerous ones.
  - Blocked %, average and p95 duration, per-tool fail rate, slowest tools.
- **One HTML file** - inline CSS, an SVG donut for success/failure/blocked, cards, most-failing table, slowest table, recent runs. No JavaScript, no external assets, prints cleanly.
- **`--json`** - the same metrics for a pipeline.
- **`demo`** - a deterministic dataset to see the whole report in one command.

## Proof from this build

```
$ python3 agentflightrecorder.py demo --html flight-report.html
reliability 91.5% · 615 attempts · 11 blocked · silent errors 2.6%
report: /path/to/flight-report.html
```

**12/12 unit tests pass** (`python3 -m unittest discover -s tests -v`): field aliases, exit-code mapping, silent errors, score and bucket math, SVG donut, HTML escaping, the blocklist, a blocked command that is never executed, a recorded success, JSONL tolerance to bad lines, demo coverage and report writing.

## What's in the ZIP

`agentflightrecorder.py` (single file, stdlib only), the 12-test suite, README and MIT LICENSE.

## Requirements

Python 3.8+ standard library only. No network access.

## Honest scope

- It measures what the log says: garbage in, garbage out. The JSONL schema is documented and aliases cover common agent formats.
- The blocklist is a guardrail, not a sandbox - do not run untrusted code with it and expect isolation.
- "Cost" is duration and failure data; it does not price tokens (no provider prices are assumed).
- The HTML report is static: no live server, no database.

---

# العربية - AgentFlightRecorderBaran

**مسجّل رحلة محلي لتشغيل الوكلاء: غلّف أمراً، سجّل كل محاولة بصيغة JSONL، واحصل على «درجة موثوقية التنفيذ» ومعدل الأخطاء الصامتة ولوحة HTML واحدة مستقلة.**

- **`run -- <command>`** يغلّف الأمر ويقيس المدة ورمز الخروج والنجاح، ويكتب سجلاً لكل محاولة، **ويطبّق قائمة حظر أمنية قبل التنفيذ**: `rm -rf /` · مسح الأقراص · `curl | sh` · مفاتيح SSH · `.env` · تجاوز الصلاحيات. المحاولة المحظورة تُسجَّل `blocked: true` و**لا تُنفَّذ**.
- **`analyze <runs.jsonl>`** يقرأ السجلات بأسماء حقول مرنة، ويحسب: **درجة الموثوقية %** = الناجح/المحاولات (والمحظور يُعرض منفصلاً)، **معدل الأخطاء الصامتة %** = إخفاقات بلا رسالة خطأ، ونسبة الحظر، ومتوسط المدة وp95، ونسبة فشل كل أداة.
- **تقرير HTML واحد** بلا JavaScript وبلا أصول خارجية: رسم SVG دائري للنجاح/الفشل/الحظر، بطاقات، جدول أكثر الخطوات فشلاً، جدول الأبطأ، وآخر التشغيلات.
- **`--json`** للأتمتة · **`demo`** لعرض كامل بأمر واحد.
- **12/12 اختباراً ناجحاً** · Python 3.8+ والمكتبة المعيارية فقط · بلا شبكة وبلا حساب وبلا تتبّع.
- **النطاق بصدق:** يقيس ما في السجل؛ قائمة الحظر حاجز وقائي وليس صندوق عزل؛ ولا يحسب أسعار التوكنات (يقيس المدة فقط).

---

**Support:** bug fixes free for one year - 📧 baranavisat@gmail.com · ☎️ / WhatsApp +90 531 326 37 22 · wa.me/905313263722
BTC: bc1q8dhtdrndxsl70e97t8grydfe6pjue37zrhzf6c · USDT-TRC20: TLWdTjqqogkXNEXGiPWsGdjFP6ioycxeWW

**License:** MIT © 2026 Baran Avisat - free to use, modify and redistribute with the copyright notice kept.

**Tags:** ai-agents, reliability, observability, evals, flight-recorder, jsonl, html-report, security, python, cli, offline
