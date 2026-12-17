"""Session briefs keep operational warnings, never global guide runs."""
import contextlib
import io
import os
import uuid

import base
import brief_notices as notices
import diagnostics as dg
import usage_report as usage

sid, tid = str(uuid.uuid4()), str(uuid.uuid4())
os.environ.update(CODEX_THREAD_ID=sid, CODEX_TURN_ID=tid)
key = ("AgentTools", sid, tid)

with contextlib.closing(base.connect()) as c, c:
    c.executescript("""
        create table guide_runs(id integer primary key, phase text, end int, reason text);
        create table guide_updates(run int, m text, data text);
    """)
    with contextlib.closing(dg.open_db()) as d, d:
        notices.prepare(d)
        # Both assigned and unassigned notices may survive an upgrade.
        d.executemany("insert into brief_pending values('batch',?,?,?,?,?)", [
            (43, "知识更新　第 43 批", sid, tid, base.now()),
            (44, "知识更新　第 44 批", "", "", 0),
        ])
        dg.evt(d, ("全局", "", ""), "index", "失败")
        dg.evt(d, (key[0], sid, "prior"), "备份", "失败", notify=1)
    c.execute("insert into guide_runs values(45,'需处理',1,'章节复核')")

dg.start(*key, "测试会话简报")
dg.skip("章节暂停或待核实")
with contextlib.redirect_stdout(io.StringIO()) as output:
    dg.finish([])
prompt = output.getvalue()
preview = usage.preview()
assert "知识更新" not in prompt and "知识更新" not in preview, preview
assert prompt.endswith(preview + "\n")
assert "自动检索　章节暂停或待核实" in preview and "实际采纳 0 项" in preview
assert "后台检查　索引失败" in preview and "补报 备份 失败" in preview
with contextlib.closing(dg.open_db()) as d, d:
    assert not d.execute("select 1 from brief_pending where source='batch' and upto=45").fetchone()
    dg.stages(d, key, preview)
    assert not notices.claim(d, sid, "next")
    assert not dg.receipt(d, (key[0], sid, "next"))
print("PASS prompt, preview, legacy batch suppression and warning acknowledgement")
