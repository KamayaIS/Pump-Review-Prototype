"""Three-step evidence-grounded local troubleshooting demo."""
import json
import os
from io import BytesIO
from datetime import date
from pathlib import Path
from uuid import uuid4

import streamlit as st
from openai import APIConnectionError, APIStatusError, OpenAI
from pydantic import ValidationError
from docx import Document
from docx.shared import Inches, Pt

from first_draft import load_context
from pump_review_schema import ReviewInput, TroubleshootingBrief

HERE = Path(__file__).resolve().parent
def load_json(name): return json.loads((HERE / name).read_text(encoding="utf-8"))
ASSETS, RECORDS, CODES = (load_json(n) for n in ("asset_registry.json", "maintenance_records.json", "manufacturer_codes.json"))

def select_relevant_records(asset_id, symptoms, alarm):
    """Keep exact-asset records whose text matches symptom/alarm context."""
    text=f"{symptoms or ''} {alarm.get('meaning','') if alarm else ''}".lower()
    keywords=set()
    if any(x in text for x in ("vibrat", "rattl", "noise", "sound")):
        keywords.update(("vibrat", "rattl", "noise", "sound", "seal", "bearing", "coupling", "alignment"))
    if any(x in text for x in ("flow", "lower", "reduced", "pressure", "pressure")):
        keywords.update(("flow", "demand", "supply", "tank", "pressure", "inlet", "suction"))
    if "dry running" in text or "dry-run" in text:
        keywords.update(("supply", "tank", "flow", "pressure", "inlet", "suction", "level"))
    if any(x in text for x in ("stop", "stopped", "alarm", "standby")):
        keywords.update(("alarm", "stop", "standby", "supply", "tank", "flow", "pressure", "inlet", "level"))
    if not keywords:
        return []
    return [r for r in RECORDS if r["asset_id"]==asset_id and any(k in r["summary"].lower() for k in keywords)]
st.set_page_config(page_title="Pump maintenance planning", layout="wide")
st.markdown("""<style>
:root{--ink:#192b3a;--muted:#5d6c76;--accent:#287b77;--accent-soft:#e8f2f0;--surface:#fffefa;--line:#d9dfdf;--canvas:#f4f5f3}
.stApp{background:var(--canvas);color:var(--ink)} section.main>div{max-width:1180px;padding-top:1.4rem}
h1,h2,h3{color:var(--ink);letter-spacing:-.02em} h1{font-size:1.7rem!important} h2{font-size:1.25rem!important} h3{font-size:1.05rem!important}
[data-testid="stHeader"]{background:transparent} [data-testid="stProgress"]>div>div{background:var(--accent)}
div[data-testid="stForm"]{background:var(--surface);border:1px solid var(--line);border-radius:12px;padding:1.2rem 1.3rem}
div[data-testid="stExpander"]{border-color:var(--line);border-radius:9px;background:var(--surface)}
div[data-testid="stAlert"]{border-radius:9px} div.stButton>button[kind="primary"],button[kind="primary"]{background:var(--accent);border-color:var(--accent);color:white;border-radius:8px;font-weight:600}
div.stButton>button{border-radius:8px;border-color:#c7d0d1;color:var(--ink)}
[data-testid="stMetric"]{background:var(--surface);border:1px solid var(--line);border-radius:9px;padding:.75rem 1rem}
[data-testid="stCaptionContainer"]{color:var(--muted)}
</style>""",unsafe_allow_html=True)
st.markdown("### Pump maintenance planning")
st.caption("Evidence-led review for centrifugal pump work handoffs")

if "stage" not in st.session_state: st.session_state.stage = "Manager report"
steps = ["Manager report", "AI analysis", "Human review / handoff"]
stage = st.session_state.stage
display_step={"Troubleshooting brief":"AI analysis","Maintenance handoff":"Human review / handoff","Human review":"Human review / handoff"}.get(stage,stage)
active=steps.index(display_step)
step_cols=st.columns(len(steps))
for i,(col,label) in enumerate(zip(step_cols,steps)):
    with col:
        color="#287b77" if i==active else "#65747e"
        weight="700" if i==active else "500"
        st.markdown(f"<div style='padding:.35rem 0;border-bottom:2px solid {color if i==active else '#d9dfdf'};color:{color};font-weight:{weight}'>{label}</div>",unsafe_allow_html=True)

def issue_title(note, alarm=None):
    text=(note or "").lower()
    if "vibrat" in text: return "Recurring vibration"
    if "rattl" in text: return "Rattling after startup"
    if "sounds off" in text: return "Unusual pump sound"
    if alarm and alarm.get("code")=="57": return "CUE 57 · Dry-running alarm"
    if "flow" in text or "lower" in text: return "Reported lower flow"
    if "stop" in text: return "Pump stopped"
    return "Pump issue review"

def render_case_heading(manager):
    st.subheader(f"{manager['asset_id']} · {issue_title(manager.get('symptoms'),manager.get('verified_alarm'))}")
    cols=st.columns(4)
    values=[("Priority",manager.get("priority","Not set")),("Impact",manager.get("additional_context") or "Not stated"),("Alarm",f"{manager['verified_alarm']['code']} · {manager['verified_alarm']['meaning']}" if manager.get("verified_alarm") else "No alarm reported"),("Report date",manager.get("report_date","Not set"))]
    for col,(label,value) in zip(cols,values):
        with col:
            st.caption(label)
            st.markdown(f"**{value}**")

def render_brief(result):
    p, b = result["payload"], result["brief"]
    mi = p["manager_input"]
    render_case_heading(mi)
    st.markdown("**AI analysis** · Suggestions for human review")
    st.caption("AI summary")
    st.write(b["summary"])
    st.caption(f"Suggested work-order label: **{b['work_order_label'] or 'Open'}** · {b['label_reason']}")
    hist={r['record_id']:r for r in p['history_records']}
    current={"record_id":"CURRENT-MANAGER-REPORT","date":mi['report_date'],"record_type":"symptom_report","summary":mi['symptoms'],"synthetic":True}
    lines=[*p['history_records'],current]
    latest=max(lines,key=lambda r:(r['date'],r['record_id']))['record_id']
    with st.expander(f"Timeline · {len(lines)-1} relevant history records",expanded=False):
        st.caption("Records marked synthetic are fictional examples created for this class demo.")
        for r in sorted(lines,key=lambda x:(x['date'], x['record_id'])):
            category="Maintenance log" if r['record_type']=="work_order" else "Symptom report"
            label=" · Latest report" if r['record_id']==latest else ""
            st.markdown(f"**{date.fromisoformat(r['date']).strftime('%b %d')} · {category}{label}** — {r['summary']} · `{r['record_id']}`")
    st.markdown("#### Possible causes · AI suggestions")
    st.caption("Observations are reported facts; causes below are uncertain proposals.")
    for c in b["possible_causes"]:
        with st.expander(f"{c.get('explanation')} · {c.get('status','possible').replace('_',' ').title()}",expanded=False):
            status=c.get('status','possible').replace('_',' ').title()
            st.markdown(f"**Status:** *{status}*  \n**For:** {'; '.join(c['supporting_evidence']) or 'No direct evidence'}  \n**Against / missing:** {'; '.join(c['weakening_evidence']) or 'No contrary evidence supplied'}  \n**Clarify:** {'; '.join(c['clarifying_information']) or 'Not specified'}")
            st.caption("Sources: " + (", ".join(source_label(x) for x in c.get("source_ids", [])) or "No source IDs"))
    if not b["possible_causes"]: st.write("The supplied information is too limited to suggest possible causes.")
    st.markdown("#### Proposed follow-up · AI suggestions")
    for i,x in enumerate(b["follow_up"],1): st.markdown(f"**{i}. {x['information_needed']}**  \n{x['reason']} · *{', '.join(source_label(s) for s in x['source_ids']) or 'No source'}*")
    with st.expander("Sources bibliography"):
        st.markdown("**MANAGER-REPORT** — Current manager-entered symptoms, alarm, priority, date, and context.")
        if p["manager_input"]["verified_alarm"]:
            a=p["manager_input"]["verified_alarm"]
            st.markdown(f"**{a['source_id']}** — {a['document_title']}, {a['section']}, printed p. {a['pdf_page']}. [Read source]({a['url']})")
        for s in p["equipment_guidance"]:
            st.markdown(f"**{s['title']}** — {s['section']}, printed p. {s['pdf_page']} · paraphrase. [Read source]({s['url']})")
        for s in p["doe_guidance"]:
            st.markdown(f"**{s['document_title']}** — {s['section']}, p. {s['pdf_page']} · {s['text_kind']}. [Read source]({s['url']})")

def source_label(source_id):
    labels={"MANAGER-REPORT":"Manager report","CUE-57":"Grundfos CUE code 57","GRUNDFOS-CR-FAULTFINDING":"Grundfos CR fault-finding guidance","DOE-VIBRATION":"DOE vibration guidance","DOE-SEALS":"DOE maintenance guidance","DOE-SYSTEM":"DOE system guidance","DOE-SERVICE":"DOE service guidance"}
    return labels.get(source_id,source_id)

if stage == "Manager report":
    st.subheader("Manager report")
    with st.form("manager_form"):
        aid=st.selectbox("Asset",list(ASSETS)); asset=ASSETS[aid]
        st.caption(f"{asset['pump_family']} · {asset['drive_model']} · {asset['service']} · fictional asset")
        demo_symptoms={"P-104":"","P-105":"P-105 stopped after CUE alarm 57. The standby pump is unavailable."}
        symptom=st.text_area("Symptoms",value=demo_symptoms.get(aid,""),placeholder="Describe what was observed, when it happens, and whether it is measured or only an impression. Example: ‘Rattling for a few seconds after startup; flow not checked.’",height=100,key=f"symptoms_{aid}")
        st.markdown(f"**{aid} · {issue_title(symptom)}**")
        options=["No displayed alarm"]+[f"{c['code']} — {c['meaning']}" for c in CODES['manufacturer_alarms'] if c['drive_model']==asset['drive_model']]
        alarm_index=next((i for i,item in enumerate(options) if aid=="P-105" and item.startswith("57 — ")),0)
        alarm_choice=st.selectbox("Displayed alarm code",options,index=alarm_index,key=f"alarm_{aid}",help="Choose a documented code. The list is filtered by the selected drive.")
        priority=st.selectbox("Manager-assigned handoff priority",["Urgent","Routine","Low"],index=0 if aid=="P-105" else 1,key=f"priority_{aid}")
        report_date=st.date_input("Report date",value=date.today())
        impact_default="Standby pump unavailable." if aid=="P-105" else ""
        additional=st.text_area("Additional context",value=impact_default,placeholder="Add reported impact and useful operating details. Example: ‘Pump stopped; standby unavailable. Started during the night shift. No readings taken.’",key=f"additional_{aid}",help="Useful details: Did the pump stop or keep running? Is a standby pump available? What service/process impact is being reported? When did it start? Any recent changes, readings, or observations? Separate measured values from impressions.")
        with st.expander("Fictional work-order label options"):
            for item in CODES["fictional_work_order_labels"]: st.write(f"**{item['label']}** — {item['meaning']}")
        submit=st.form_submit_button("Continue to AI analysis →",type="primary")
    if submit:
        code=alarm_choice.split(" — ",1)[0] if alarm_choice!="No displayed alarm" else ""
        alarm=next((a for a in CODES['manufacturer_alarms'] if a['drive_model']==asset['drive_model'] and a['code']==code),None)
        recs=select_relevant_records(aid,symptom,alarm)
        if alarm:
            alarm=dict(alarm)
            alarm['source_id']=f"CUE-{alarm['code']}"
        brief_context=load_context()
        payload={"manager_input":{"source_id":"MANAGER-REPORT","asset_id":aid,"symptoms":symptom,"displayed_alarm_code":code or None,"verified_alarm":alarm,"priority":priority,"report_date":report_date.isoformat(),"additional_context":additional},"history_records":recs,"equipment_guidance":[{"id":"GRUNDFOS-CR-FAULTFINDING","title":"CR, CRI, CRN, CRT Installation and Operating Instructions","section":"20. Fault finding","pdf_page":31,"url":"https://api.grundfos.com/literature/Grundfosliterature-6679374.pdf#page=31","text":"The fault-finding table lists possible explanations for reduced performance or no water delivery, including rotation direction, priming or air binding, clogged strainers or valves, suction lift, leaks, wear, blockage, or coupling setting. These possibilities require distinguishing evidence."}],"doe_guidance":[x.model_dump() for x in brief_context.source_passages],"fictional_label_catalog":CODES['fictional_work_order_labels']}
        st.session_state.manager_payload=payload
        st.session_state.stage="Troubleshooting brief"
        st.rerun()

elif stage == "Troubleshooting brief":
    st.subheader("AI analysis")
    payload=st.session_state.get("manager_payload")
    if not payload:
        st.info("Complete the manager report first.")
        if st.button("← Go to manager report"): st.session_state.stage="Manager report"; st.rerun()
    else:
        if "case_result" not in st.session_state:
            if not os.environ.get("OPENAI_API_KEY","").strip(): st.error("OPENAI_API_KEY is missing from this terminal session.")
            elif st.button("Generate AI analysis",type="primary"):
                instructions="""Prepare a helpful, cautious troubleshooting brief using the supplied note, asset-specific relevant dated records, verified alarm metadata, manufacturer context and DOE context. Explain possible contributing causes as suggestions, never as confirmed diagnoses. Do not invent measurements, events or causes. Separate drive-reported alarm meaning from underlying possible causes. Preserve impressions as unmeasured. Cite only supplied source IDs. For the manager input cite MANAGER-REPORT; for a verified drive alarm cite its source_id such as CUE-57; for timeline use supplied record IDs. Never cite generic names like manager_input or verified_alarm. Keep each cause concise: short name, status possible/weakly_supported/unknown, concise evidence for/against/missing, concise clarification, and source IDs. Use supplied timeline IDs for historical claims. For each follow-up provide one-sentence action, one-sentence reason, and supporting source IDs. Allow an empty cause list. Follow-up gathers information and seeks qualified review only; no repair/operation/restart/inspection procedures. Select the single best fictional work-order label based on current symptoms and verified alarm; never suggest VIB unless current symptoms explicitly report vibration. For code 57 Dry running, consider DRY. If evidence is insufficient, leave the label open. Explain label choice briefly. Labels are fictional work-order routing labels, not manufacturer alarm codes. Make five original note-only tags with exact quotes or unknown."""
                try:
                    with st.spinner("Generating possibilities and evidence…"),OpenAI(timeout=45,max_retries=0) as client:
                        response=client.responses.parse(model=os.environ.get("PUMP_REVIEW_MODEL","gpt-6-luna"),instructions=instructions,input=json.dumps(payload),text_format=TroubleshootingBrief,store=False)
                    brief=response.output_parsed
                    if brief is None: raise ValueError("Incomplete response")
                    # Normalize common model aliases to the app's traceable source IDs.
                    alias_map={"manager_input":"MANAGER-REPORT"}
                    if payload["manager_input"]["verified_alarm"]:
                        alias_map["verified_alarm"]=payload["manager_input"]["verified_alarm"]["source_id"]
                    brief_data=brief.model_dump()
                    for group in (brief_data["possible_causes"],brief_data["follow_up"]):
                        for item in group:
                            item["source_ids"]=[alias_map.get(source_id,source_id) for source_id in item["source_ids"]]
                    brief=TroubleshootingBrief.model_validate(brief_data)
                    selected={r['record_id'] for r in payload['history_records']}
                    if any(i not in selected for i in brief.timeline_record_ids): raise ValueError("Invalid record citation")
                    allowed=selected|{s['id'] for s in payload['equipment_guidance']}|{s['passage_id'] for s in payload['doe_guidance']}|{"MANAGER-REPORT"}
                    if payload["manager_input"]["verified_alarm"]: allowed.add(payload["manager_input"]["verified_alarm"]["source_id"])
                    if any(not set(i.source_ids).issubset(allowed) for i in brief.follow_up): raise ValueError("Invalid source citation")
                    if any(not set(i.source_ids).issubset(allowed) for i in brief.possible_causes): raise ValueError("Invalid cause citation")
                    st.session_state.case_result={"payload":payload,"brief":brief.model_dump(mode="json"),"review":{}}
                    st.rerun()
                except APIConnectionError: st.error("Could not reach the API. Check your connection and retry.")
                except APIStatusError as e: st.error(f"OpenAI API error {e.status_code}. Check credentials, model access, billing, or quota.")
                except (ValidationError,ValueError): st.error("The response was incomplete or failed evidence validation. Retry the brief.")
                except Exception: st.error("The response could not be processed. Retry the brief.")
        result=st.session_state.get("case_result")
        if result:
            render_brief(result)
            if st.button("Continue to human review →",type="primary"): st.session_state.stage="Human review"; st.rerun()
        if st.button("← Manager report"): st.session_state.stage="Manager report"; st.rerun()

elif stage == "Human review":
    st.subheader("Human review / handoff")
    result=st.session_state.get("case_result")
    if not result:
        st.info("Generate the troubleshooting brief before reviewing it.")
        if st.button("← Go to manager report"): st.session_state.stage="Manager report"; st.rerun()
    else:
        b=result['brief']
        render_case_heading(result['payload']['manager_input'])
        st.caption("Approve or reject AI proposals, then add any planner recommendations. Only approved items go into the handoff.")
        st.divider(); st.subheader("Reviewer-approved causes")
        st.caption("Keep the suggestions you approve, reject others, or add a cause as ‘cause — additional information.’")
        if "extra_causes" not in result: result["extra_causes"]=[]
        if "cause_keep" not in result: result["cause_keep"]=[True]*len(b["possible_causes"])
        while len(result["cause_keep"]) < len(b["possible_causes"])+len(result["extra_causes"]): result["cause_keep"].append(True)
        approved_causes=[]
        cause_candidates=[{"Cause":c["explanation"],"Status":c.get("status","possible").replace("_"," ").title(),"Additional information":"; ".join(c["supporting_evidence"])} for c in b["possible_causes"]]+result["extra_causes"]
        for i,c in enumerate(cause_candidates):
            keep=st.checkbox(f"Keep: {c['Cause']}",value=result["cause_keep"][i],key=f"keep_cause_{i}")
            result["cause_keep"][i]=keep
            if keep:
                st.caption(f"*{c['Status']}* · {c['Additional information'] or 'No supporting detail provided'}")
                approved_causes.append(c)
        with st.form("add_cause_form"):
            new_cause=st.text_input("Add cause",placeholder="Example: Possible inlet restriction")
            new_cause_info=st.text_input("Additional information",placeholder="Evidence, missing facts, or why this may fit")
            add_cause=st.form_submit_button("Add cause")
        if add_cause and new_cause.strip():
            result["extra_causes"].append({"Cause":new_cause.strip(),"Status":"Unknown","Additional information":new_cause_info.strip()})
            st.rerun()
        st.subheader("Reviewer-approved follow-up")
        st.caption("Keep or reject each AI action, or add a follow-up as ‘action — why.’")
        if "extra_followups" not in result: result["extra_followups"]=[]
        if "follow_keep" not in result: result["follow_keep"]=[True]*len(b["follow_up"])
        while len(result["follow_keep"]) < len(b["follow_up"])+len(result["extra_followups"]): result["follow_keep"].append(True)
        approved_followups=[]
        follow_candidates=[{"Action":f["information_needed"],"Why":f["reason"],"Source IDs":", ".join(f["source_ids"])} for f in b["follow_up"]]+result["extra_followups"]
        for i,f in enumerate(follow_candidates):
            keep=st.checkbox(f"Keep: {f['Action']}",value=result["follow_keep"][i],key=f"keep_follow_{i}")
            result["follow_keep"][i]=keep
            if keep:
                st.caption(f"Why: {f['Why']} · Sources: {f['Source IDs']}")
                approved_followups.append(f)
        with st.form("add_followup_form"):
            new_action=st.text_input("Add follow-up",placeholder="Example: Obtain comparable flow readings")
            new_why=st.text_input("Why does it matter?",placeholder="Explain what this information would help confirm or rule out")
            add_follow=st.form_submit_button("Add follow-up")
        if add_follow and new_action.strip():
            result["extra_followups"].append({"Action":new_action.strip(),"Why":new_why.strip(),"Source IDs":"Reviewer-added"})
            st.rerun()
        summary=st.text_area("Summary for maintenance handoff",value=result.get("approved_summary",b["summary"]),height=90)
        result["approved_summary"]=summary
        note=st.text_area("Reviewer note (optional)",value=result.get("reviewer_note",""),help="Explain why you rejected an AI cause or follow-up, or why you added one. Note evidence gaps, conflicting records, or a reviewer judgment that should travel with the handoff.")
        result["reviewer_note"]=note
        st.caption("AI suggestions remain preserved separately from these reviewer-approved edits.")
        if st.button("Create reviewed handoff",type="primary"):
            with st.spinner("Generating maintenance handoff report from approved content…"):
                result["handoff"]={"summary":summary.strip(),"causes":approved_causes,"follow_up":approved_followups,"timeline":[*b["timeline_record_ids"],"CURRENT-MANAGER-REPORT"],"reviewer_note":note}
                st.session_state.stage="Maintenance handoff"
            st.rerun()
        if st.button("← Back to AI analysis"): st.session_state.stage="Troubleshooting brief"; st.rerun()
        with st.expander("AI analysis and evidence · Reference"):
            render_brief(result)

elif stage == "Maintenance handoff":
    result=st.session_state.get("case_result")
    if not result or not result.get("handoff"):
        st.info("Review and approve causes and follow-up before creating a handoff report.")
        if st.button("← Go to human review"): st.session_state.stage="Human review"; st.rerun()
    else:
        b=result['brief']
        if result.get('handoff'):
            p=result['payload']; handoff=result['handoff']; mi=p['manager_input']
            st.divider(); st.subheader("Reviewed maintenance handoff")
            alarm=mi['verified_alarm']
            alarm_text=f"{alarm['code']} — {alarm['meaning']}" if alarm else "No alarm reported"
            render_case_heading(mi)
            st.markdown("#### Summary"); st.write(handoff['summary'])
            st.markdown("#### Key timeline")
            records={r['record_id']:r for r in p['history_records']}
            current={"record_id":"CURRENT-MANAGER-REPORT","date":mi['report_date'],"record_type":"symptom_report","summary":mi['symptoms']}
            records[current['record_id']]=current
            def compact_source(source_id):
                if source_id in records:
                    record=records[source_id]
                    date_label=date.fromisoformat(record['date']).strftime("%b %d").replace(" 0"," ")
                    kind="work order" if record['record_type']=="work_order" else "shift log"
                    return f"{date_label} {kind}"
                return source_label(source_id)
            for rid in sorted(handoff['timeline'],key=lambda x:records[x]['date']):
                r=records[rid]; typ="work order" if r['record_type']=="work_order" else "symptom report"
                st.write(f"{r['date']} · {typ}: {r['summary']} [{rid}]")
            st.markdown("#### Human-approved possible causes")
            for c in handoff['causes']:
                status=c.get('Status','Unknown').replace('_',' ').title()
                st.markdown(f"**{c.get('Cause')}** — *{status}* · {c.get('Additional information','')}")
            st.markdown("#### Human-approved follow-up")
            for f in handoff['follow_up']: st.write(f"{f.get('Action')} Why: {f.get('Why')} · Sources: {', '.join(compact_source(x.strip()) for x in str(f.get('Source IDs','')).split(',') if x.strip())}")
            # Keep this list about unresolved facts in the supplied input and records;
            # never derive it from AI cause proposals.
            # Uncertainties describe this manager report, not older timeline events.
            evidence_text=" ".join([mi.get('symptoms',''), mi.get('additional_context','')]).lower()
            uncertain=["The supplied information does not establish the underlying cause."]
            has_flow_measurement="measured flow:" in evidence_text or "flow measurement:" in evidence_text
            flow_gap_reported=any(term in evidence_text for term in ("no comparable flow", "no flow measurement", "flow not measured", "flow not checked", "haven't checked the flow", "not checked the flow"))
            if any(term in evidence_text for term in ("flow", "lower", "reduced")) and (flow_gap_reported or not has_flow_measurement):
                uncertain.append("Flow is described, but comparable measured flow data is not supplied.")
            has_vibration_data=any(term in evidence_text for term in ("vibration readings:", "vibration trend:"))
            vibration_gap_reported="no instrument readings" in evidence_text or "no vibration readings" in evidence_text
            if any(term in evidence_text for term in ("vibration", "vibrating")) and (vibration_gap_reported or not has_vibration_data):
                uncertain.append("Vibration is reported, but dated readings or a trend are not supplied.")
            if "no electrical inspection" in evidence_text:
                uncertain.append("No electrical inspection is recorded in the supplied context.")
            if any(term in evidence_text for term in ("sound", "noise", "rattl", "humming", "hum ")):
                uncertain.append("The source of the reported sound has not been identified.")
            st.markdown("#### What remains uncertain")
            for item in uncertain: st.write(f"• {item}")
            st.caption("Synthetic data for a class prototype. Manufacturer guidance is paraphrased; see Sources in the app.")
            # Browser print and clipboard use only the reviewer-approved handoff content.
            import html
            handoff_text=f"{mi['asset_id']} | {mi['priority']} | Impact: {mi['additional_context'] or 'Not stated'} | Alarm: {alarm_text}\n\nSUMMARY\n{handoff['summary']}\n\nTIMELINE\n"+"\n".join(f"{records[r]['date']} {records[r]['summary']} [{r}]" for r in handoff['timeline'])+"\n\nPOSSIBLE CAUSES\n"+"\n".join(f"{c.get('Cause')} — {c.get('Additional information','')}" for c in handoff['causes'])+"\n\nPROPOSED FOLLOW-UP\n"+"\n".join(f"{f.get('Action')} — {f.get('Why')} · Sources: {', '.join(compact_source(x.strip()) for x in str(f.get('Source IDs','')).split(',') if x.strip())}" for f in handoff['follow_up'])+"\n\nWHAT REMAINS UNCERTAIN\n"+"\n".join(uncertain)+"\n\nSynthetic data for a class prototype."
            escaped=html.escape(handoff_text)
            print_html=f"""<html><body><button onclick='navigator.clipboard.writeText(document.getElementById("handoff").innerText)'>Copy handoff</button><pre id='handoff' style='display:none'>{escaped}</pre></body></html>"""
            import streamlit.components.v1 as components
            if len(handoff_text)<100_000:
                components.html(print_html,height=55,scrolling=False)
                doc=Document()
                sec=doc.sections[0]; sec.top_margin=Inches(.45); sec.bottom_margin=Inches(.45); sec.left_margin=Inches(.55); sec.right_margin=Inches(.55)
                normal=doc.styles['Normal']; normal.font.name='Arial'; normal.font.size=Pt(9)
                from docx.shared import RGBColor
                normal.font.color.rgb=RGBColor(25,43,58)
                doc.styles['Heading 1'].font.color.rgb=RGBColor(25,43,58)
                doc.styles['Heading 2'].font.color.rgb=RGBColor(40,123,119)
                doc.add_heading(f"{mi['asset_id']} · {issue_title(mi['symptoms'],alarm)}",0)
                doc.add_paragraph(f"Priority: {mi['priority']}   Impact: {mi['additional_context'] or 'Not stated'}   Alarm: {alarm_text}")
                def word_section(title): doc.add_heading(title,level=2)
                word_section('Summary'); doc.add_paragraph(handoff['summary'])
                word_section('Timeline')
                for rid in sorted(handoff['timeline'],key=lambda x:records[x]['date']):
                    r=records[rid]; typ='work order' if r['record_type']=='work_order' else 'symptom report'; doc.add_paragraph(f"{r['date']} · {typ}: {r['summary']} [{rid}]",style='List Bullet')
                word_section('Possible causes')
                for c in handoff['causes']: doc.add_paragraph(f"{c.get('Cause')} — {c.get('Status','Unknown')}. {c.get('Additional information','')}",style='List Bullet')
                word_section('Proposed follow-up')
                for f in handoff['follow_up']: doc.add_paragraph(f"{f.get('Action')} — {f.get('Why')} · Sources: {', '.join(compact_source(x.strip()) for x in str(f.get('Source IDs','')).split(',') if x.strip())}",style='List Bullet')
                word_section('What remains uncertain')
                for item in uncertain: doc.add_paragraph(item,style='List Bullet')
                footer=sec.footer.paragraphs[0]; footer.alignment=2
                footer.add_run('Synthetic demo records · Manufacturer guidance paraphrased').font.size=Pt(8)
                output=BytesIO(); doc.save(output)
                st.download_button("Download handoff as Word (.docx)",output.getvalue(),"pump-maintenance-handoff.docx","application/vnd.openxmlformats-officedocument.wordprocessingml.document")
        if st.button("← Back to human review"): st.session_state.stage="Human review"; st.rerun()
