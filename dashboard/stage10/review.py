"""Streamlit research dashboard. All business evidence comes from the Stage 9 API."""
import json
import sys
from html import escape
from http.client import HTTPException
from pathlib import Path

import streamlit as st

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))
from evidence_client import BASE, get, verify_service

st.set_page_config(page_title="Olist · Delivery risk review", page_icon="📦", layout="wide")
st.html("""<style>
[data-testid="stMainBlockContainer"]{max-width:1140px;padding-top:3.9rem;padding-bottom:2rem}
.ol-top{display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap;
 font-size:12px;font-weight:700;letter-spacing:1.4px;text-transform:uppercase;border-bottom:1px solid #a8bfba;padding-bottom:15px}
.ol-top b{display:inline-block;background:#00695d;color:#fff;border-radius:5px;padding:5px 10px;margin-right:10px}
.ol-top span{color:#933c22}.ol-title{font:normal clamp(34px,4vw,52px)/1.1 Georgia,serif;letter-spacing:-1px;margin:4px 0 10px}
.ol-sub{font-size:16px;color:#3b565c;max-width:890px;line-height:1.5}
.ol-cards{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));background:#143943;border-radius:12px;color:white;padding:20px 0;row-gap:13px}
.ol-cards>div{border-left:1px solid #44636b;padding:0 22px}.ol-cards>div:first-child{border:0}
.ol-cards b{font-size:clamp(24px,3vw,34px);font-weight:700;display:block;font-variant-numeric:tabular-nums}
.ol-cards small{color:#d9e9e7;font-size:14px}
.ol-panel{background:white;border:1px solid #dce5e0;padding:21px 24px;border-radius:12px}
.ol-heading{font-size:19px;font-weight:700;letter-spacing:-.25px;margin-bottom:6px}
.ol-note{font-size:14px;line-height:1.5;color:#486268;margin-top:10px}
.ol-bar{display:grid;grid-template-columns:minmax(85px,140px) minmax(30px,1fr) 84px;gap:12px;align-items:center;font-size:15px;margin:15px 0}
.ol-bar strong{text-align:right;font-variant-numeric:tabular-nums}
.ol-bg{background:#edf1ef;border-radius:3px;position:relative;height:16px}.ol-fill{height:100%;border-radius:3px}
.ol-range{position:absolute;top:0;height:100%;background:repeating-linear-gradient(120deg,#d3deda,#d3deda 3px,#9aada9 3px,#9aada9 5px)}
.ol-call{border-left:4px solid #b84924;border-radius:4px;padding:13px 16px;background:#fbece4;color:#80351f;line-height:1.55}
.ol-pair{display:grid;grid-template-columns:1fr 1fr;gap:14px}
.ol-badge{display:inline-block;font-size:12px;font-weight:700;letter-spacing:.6px;color:#006659;background:#e0f2ec;border-radius:5px;padding:4px 8px;margin-bottom:9px}
.ol-warn{color:#8b371a;background:#fce9dd}
@media(max-width:660px){.ol-cards,.ol-pair{grid-template-columns:1fr}.ol-cards>div{border-left:0}.ol-bar{grid-template-columns:87px 1fr 64px;font-size:13px;gap:6px}.ol-panel{padding:16px}.ol-top{font-size:11px}.ol-note{font-size:13px}}
</style>""")
st.html('<div class="ol-top"><div><b>Olist</b> Delivery risk review</div><span>Historical study · V1 rejected</span></div>')
view = st.radio("Choose an analysis", ["Final evaluation", "Monitoring replay", "V2 research"],
                horizontal=True, label_visibility="collapsed")
evidence = {}


def fetch(name, **params):
    payload = get('/api/v1/' + name, **params)
    evidence[name] = payload
    return payload


def title(heading, text):
    st.html(f'<div class="ol-title">{escape(heading)}</div><div class="ol-sub">{escape(text)}</div>')


def cards(*items):
    content = ''.join(f'<div><small>{escape(label)}</small><b>{escape(val)}</b><small>{escape(detail)}</small></div>'
                      for label, val, detail in items)
    st.html(f'<div class="ol-cards">{content}</div>')


def bars(heading, values, note, percent=False):
    scale = max([max(lo, hi) for _, lo, hi, _ in values] + [1e-9]) * 1.04
    body = ''
    for name, lo, hi, color in values:
        label = f'{lo:.2%}' if percent else f'{lo:,.2f}'.rstrip('0').rstrip('.')
        body += f'''<div class="ol-bar"><div>{escape(name)}</div><div class="ol-bg">
        <div class="ol-fill" style="width:{lo/scale*100:.4f}%;background:{color}"></div>
        <div class="ol-range" style="left:{lo/scale*100:.4f}%;width:{(hi-lo)/scale*100:.4f}%"></div>
        </div><strong>{label}</strong></div>'''
    st.html(f'<div class="ol-panel"><div class="ol-heading">{escape(heading)}</div>{body}'
            f'<div class="ol-note">{escape(note)}</div></div>')


def callout(text):
    st.html(f'<div class="ol-call">{escape(text)}</div>')


def final_view():
    study = fetch('experiments/5G')
    rows = {r['configuration']: r for r in study['results']}
    geo, prior = rows['Geo'], rows['Prior']
    title('Did the ranking earn its place?', 'July and August 2018 · Each approach received the same monthly review budget. The team could inspect approximately 10% of eligible orders.')
    cards(('Eligible orders', f"{study['eligible']:,}", 'Eventually delivered'),
          ('Review slots', f"{study['review_slots']:,}", 'Two monthly queues'),
          ('Confirmed delays found', f"{geo['known_late_found']:.0f}", f"Random expectation {prior['known_late_found']:.2f}"))
    ranks = [('Geo · V1', 'Geo', '#b84d2a'), ('Timing only', 'Timing', '#0d766b'), ('Random', 'Prior', '#647e88')]
    bars('Average monthly precision in the review queue',
         [(label, rows[k]['precision_lower'], rows[k]['precision_upper'], c) for label, k, c in ranks],
         'Solid bars show confirmed late orders as a share of review capacity. Stripes extend to the upper bound if every pending review was late. Each month has equal weight.', True)
    callout(f"V1 reached at most {geo['precision_upper']:.3%} precision. Even the lower bound for random review was {prior['precision_lower']:.3%}. Keep V1 out of operations.")
    with st.expander('Inspect the comparison counts'):
        st.table([{'Method': label, 'Known late': f"{rows[key]['known_late_found']:.2f}",
                   'Pending': f"{rows[key]['pending_selected']:.2f}",
                   'Lower': f"{rows[key]['precision_lower']:.3%}", 'Upper': f"{rows[key]['precision_upper']:.3%}"}
                  for label, key, _ in ranks])
        st.caption('Ties at the review boundary receive fractional credit. Random counts are expected values. Bounds cover unresolved outcomes only.')


def signal_box(name, value, warning, detail):
    tag = 'REVIEW' if warning else 'BELOW LIMIT'
    return f"""<div class="ol-panel"><div class="ol-badge {'ol-warn' if warning else ''}">{tag}</div>
       <div class="ol-heading">{name} &nbsp; {value}</div><div class="ol-note">{escape(detail)}</div></div>"""


def monitoring():
    title('What could the team see at approval?', 'Compare scorable approvals with the pooled April–June 2018 reference. The delivery promise is a diagnostic field. It never entered the V1 score.')
    month = st.radio('Approval month', ['July 2018', 'August 2018'], index=1, horizontal=True)
    period = '2018-07' if month == 'July 2018' else '2018-08'
    with st.expander('Adjust the illustrative alert thresholds'):
        a, b = st.columns(2)
        plim = a.slider('Promise shift in percentage points', 1.0, 25.0, 5.0, .5)
        slim = b.slider('Score distribution shift', .01, .20, .10, .01)
        st.caption('These limits were chosen after investigating the failure. Adjusting them changes only the labels below.')
    response = fetch('monitoring/' + period, short_limit_pp=plim, score_limit=slim)
    x = response['current']
    cards(('Approvals', f"{x['approvals']:,}", f"{x['scored']:,} scored"),
          ('Short promises', f"{x['short_share']:.2%}", f"{x['short_count']:,} of {x['promise_count']:,} valid"),
          ('Mean score', f"{x['score_mean']:.2%}", f"90th percentile {x['score_p90']:.2%}"))
    p = signal_box('Short promises', f"{x['short_change_pp']:+.2f} pp", response['short_shift_alert'],
                   f"Change in the share with 0–7 days remaining. Review at {plim:g} percentage points.")
    s = signal_box('Score shift', f"{x['score_total_variation']:.4f}", response['score_shift_alert'],
                   f"Total variation between binned score distributions. Review at {slim:.2f}.")
    st.html('<div class="ol-pair">' + p + s + '</div>')
    routes = x['routes']
    same = routes['same_state']
    bars(f"Who received the {x['review_slots']:,} simulated review slots?",
         [(lab, routes[k]['review_slots'], routes[k]['review_slots'], '#0b766b')
          for k, lab in [('same_state','Same state'),('all_interstate','Interstate'),('mixed','Mixed')]],
         f"Same-state orders accounted for {same['orders']:,} of {x['scored']:,} scored approvals ({same['orders']/x['scored']:.2%}). "
         f"{x['unscored']} approvals lacked items. {x['issues']['missing_or_past_promise']} promises were missing or had already passed.")
    if st.toggle('Reveal later delivery outcomes', key='reveal_' + period):
        result = fetch('outcomes/' + period)
        y = result['metrics']
        st.subheader('Original evaluation cohort')
        st.write(f"Of {y['eligible']:,} eligible orders, the original evaluation reviewed {y['slots']:,}. "
                 f"It required eventual delivery. The broader simulation above used {x['review_slots']:,} slots. "
                 f"Deliveries before {y['cutoff_exclusive']} determine observed outcomes.")
        cards(('Known late found', f"{y['found']:.0f} / {y['late']}", f"Recall {result['recall']:.2%}"),
              ('Missed delays', f"{y['missed']:.0f}", f"{y['pending']} unresolved orders"),
              ('Random expectation', f"{result['expected_random_confirmed']:.2f}", 'Confirmed late orders'))
        if y['below_random_even_at_upper_bound']:
            callout('V1 performed below random review. This result supports the rejection decision.')
        else:
            st.info('The precision bounds overlap. July alone does not settle the decision.')
    st.caption('The export cannot verify the original promise or the seller and destination values at approval. The reference overlaps training.')


def research():
    title('Did the delivery promise help?', 'The comparison adds the logarithm of one plus calendar days remaining to the geography model. These experiments followed the V1 failure analysis.')
    selection = st.radio('Development period', ['October 2017 – March 2018', 'June 2018'], index=1, horizontal=True)
    june = selection == 'June 2018'
    study = fetch('experiments/' + ('6D' if june else '6C'))
    rows = {r['configuration']: r for r in study['results']}
    old, new = rows['Geo'], rows['Geo+days']
    gain = new['known_late_found'] - old['known_late_found']
    cards(('Orders evaluated', f"{study['eligible']:,}", 'Development only'),
          ('Review slots', f"{study['review_slots']:,}", 'Same for each method'),
          ('Additional late orders found', f"{gain:+.0f}", 'Simulated detections'))
    bars('Confirmed late orders in the review queue',
         [(r['configuration'], r['known_late_found'], r['known_late_found'], c)
          for r, c in [(old, '#647e88'), (new, '#0d766b')]],
         'The study counts which delays entered the queue. It cannot show how many delays a team would have prevented.')
    st.table([{'Model': r['configuration'], 'Min precision': f"{r['precision_lower']:.3%}",
               'Average precision': f"{r['average_precision']:.5f}", 'Brier score': f"{r['brier']:.6f}"}
              for r in (old, new)])
    if june:
        st.write(f"Among observed June orders, the revised model predicted {new['mean_prediction']:.2%} risk on average. "
                 f"The observed late rate was {rows['Prior']['average_precision']:.2%}. ")
    else:
        st.caption('Precision and Brier score use equal monthly weights. Detection counts sum the six monthly queues.')
    callout('Keep V2 in research. The V1 test inspired this feature. A fresh evaluation must cover short deadlines and verify when the original promise was available.')


try:
    evidence['decision'] = verify_service()
    {'Final evaluation': final_view, 'Monitoring replay': monitoring, 'V2 research': research}[view]()
except (OSError, HTTPException, ValueError, KeyError, TypeError, AttributeError) as exc:
    st.error(f'Unable to verify local evidence. Check {BASE}/health and restart Stage 10. {exc}')
    st.stop()

st.divider()
left, right = st.columns([2, 1])
left.caption('Olist · Retrospective analysis of Brazilian e-commerce orders. The research service has no live order-scoring endpoint.')
right.download_button('Download view data', json.dumps(evidence, indent=2), file_name='olist_view.json', mime='application/json')
with st.expander('See the API requests behind this view'):
    for path in evidence:
        url = BASE + '/api/v1/' + path
        if path.startswith('monitoring/'):
            url += f"?short_limit_pp={evidence[path]['short_limit_pp']}&score_limit={evidence[path]['score_limit']}"
        st.markdown(f'[GET {path}]({url})')
