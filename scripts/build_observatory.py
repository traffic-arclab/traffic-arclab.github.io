#!/usr/bin/env python3
"""Build the Cybersecurity Observatory page from data/observatory.json.

    observatory/index.html   catalogue of network-attack datasets
                             and the form to submit a new dataset
    observatory/faq.html     questions about the datasets, answered from the catalogue

The home page also gets a band that presents the Observatory
(between the OBSERVATORY-FEATURE markers), with a "New" badge until "new_until".

While "hidden" is true (work in progress) the page is still built at its address, but
it is not linked anywhere: no top-bar entry, no home band, and search engines are asked
not to index it (the news items marked "hidden" are skipped by build_news.py).

The page has the site layout (header, menu and footer, through build_datasets.frame)
and its own address, https://traffic-arclab.github.io/observatory/, so it can be
shared on its own. It has its own entry, "Dataset Observatory", in the top bar of every page (written by build_datasets.render_menu).

The records come from the Excel list (scripts/import_observatory.py) plus what is
added by hand in the JSON: "origin": "web" (found online, not shown on the page), "family",
"derived_from", "paper" {cite, doi} and "notes". The records of the paper tables also have
"category" (the table: enterprise, iot, malware, industrial, automotive, v2x, uav, 5g), "year",
"representation" (PCAP, PCAP + derived, Derived only, Bus / V2X msgs), "evidence" (how the
distribution source was checked: verified, secondary, publisher, unconfirmed) and "access"
(registration, request, restricted = registration or request, undocumented, unavailable = withdrawn or
not yet released; open when missing).
The domain filter is the paper table of the record (else "not yet in a paper table"); the task and data type
groups are computed from the free-text fields of each record.

The rows of a paper table that has been reviewed (tab:rev-enterprise for now) carry its columns:
"artifact" {traces, derived}, "acquisition" (real, hybrid, emulated, mix), "labeling" (binary, multiclass,
weak, none), "classes" {benign, attack, benign_subclasses, attck: the attack classes are MITRE ATT&CK tactics or techniques}, "attack_families" (keys of FAMILIES; null
when not documented, then the attack filter is computed from the text), "derivation_tool" and
"size" {gb, count}. "parents" lists the ids of the records a dataset is derived from: the dialog of a
parent shows its derived datasets as small cards, and the one of a child links back to its parents;
"parents_text" names sources that are not catalogue records (shown as text; an entry can also be
{name, title, doi} to link the publication of the source), and "derived": true marks
a derivative whose source is not yet identified.

The form sends the submissions to the Google Apps Script web app in "submit_endpoint"
(scripts/google-apps-script/dataset-downloads.gs, sheet "Observatory submissions");
while it is empty the form opens an email to "contact", with the addresses of "cc" in copy.

The search bar is AI-assisted when "ai_endpoint" is set (the same web app, action
"observatory_ai"): the web app asks a Llama model to rank the catalogue for a query, or
to suggest datasets in a chat, and returns the record ids with the reason of each choice.
The model only sees observatory/catalogue.json, written here (one line per family head),
and the page shows only ids that are in the catalogue. While "ai_endpoint" is empty
the bar is a keyword search and the chat is not shown.

Standard library only.
"""
import json
import os
import re
from datetime import date, timedelta
from urllib.parse import quote, urlparse

import build_datasets as site
import observatory_changelog

ROOT = site.ROOT
DATA = os.path.join(ROOT, 'data', 'observatory.json')
OUT = os.path.join(ROOT, 'observatory')
esc = site.esc

# The 17 categories of the paper tables: a record listed in one of them has its table in "category",
# which alone gives its domain filter and colour (the others are UNCLASSIFIED). The patterns are no
# longer used to guess a category from the free text.
DOMAINS = [
    ('v2x', 'Vehicular V2X', r'V2X|VANET'),
    ('automotive', 'Automotive (CAN, Ethernet)', r'CAN|Automotive|vehicle|IoV'),
    ('uav', 'UAV and drones', r'UAV|Drone|FANET'),
    ('industrial', 'ICS and OT', r'ICS|\bOT\b|Modbus|DNP3|SCADA|Smart grid|Power|Water|Electrical'),
    ('5g', '5G and mobile core', r'5G'),
    ('wireless', 'Wireless and LPWAN', r'Wi-Fi|802\.11|LoRaWAN|LPWAN|Wireless|Maritime'),
    ('iot', 'IoT, IIoT and IoMT', r'IoT|IoMT'),
    ('mobile', 'Mobile (Android)', r'Android'),
    ('malware', 'Malware, botnet and C2', r'Malware|Botnet|C2|Sandbox'),
    ('sdn', 'SDN and cloud', r'\bSDN\b|[Cc]loud'),
    ('ddos', 'DDoS', r'DDoS|\bDoS\b'),
    ('encrypted', 'Encrypted traffic', r'TLS|Encrypted|VPN|Tor\b|Darknet|QUIC|PQC'),
    ('web', 'DNS and web', r'DNS|DoH|\bWeb\b|HTTP'),
    ('backbone', 'Backbone, ISP and honeypots', r'backbone|ISP|[Hh]oneypot'),
    ('benign', 'Benign reference traffic', r'Benign'),
    ('enterprise', 'Enterprise and general IP', r''),
]
TASKS = [
    ('malware', 'Malware and C2 traffic', r'Malware|C2|Botnet|botnet'),
    ('misbehavior', 'Misbehavior, spoofing, jamming', r'Misbehavior|Spoofing|Jamming'),
    ('benign', 'Benign baseline and classification', r'Benign|baseline|Tor/nonTor|Darknet|application identification'),
    ('anomaly', 'Anomaly detection', r'^(?!.*(IDS|[Ii]ntrusion)).*anomal'),
    ('intrusion', 'Intrusion and attack detection', r''),
]
FORMATS = [
    ('packets', 'Packet captures', r'PCAP|[Pp]acket|tcpdump|[Cc]aptures|traffic traces|Network traffic'),
    ('flows', 'Flow records', r'[Ff]low|NetFlow|Argus|Zeek|Bro\b|[Cc]onnection'),
    ('messages', 'Bus and protocol messages', r'CAN|V2X|message|HTTP request'),
    ('features', 'Feature tables', r'CSV|[Ff]eature|Parquet|[Tt]abular|PKL|JSON|records|statistics'),
    ('logs', 'Logs and alerts', r'(?<!ancillary )\b[Ll]ogs?\b|LOG|Snort|Suricata|alert'),   # "ancillary logs (capture-dependent)" is not a released log
]
# Finer filters, matched on name, task, domain and data of each record (a record can have several values).
ATTACKS = [
    ('botnet', 'Botnet', r'[Bb]otnet|Bot-IoT|BaIoT'),
    ('ddos', 'DDoS and DoS', r'DDoS|\bDoS\b|Bus-Off|battery depletion'),
    ('c2', 'Command and control', r'\bC2\b|command-control|command and control'),
    ('malware', 'Malware', r'[Mm]alware|MalDroid|AndMal|[Aa]dware'),
    ('apt', 'APT and multi-stage', r'\bAPT\b|[Mm]ulti-stage|[Rr]ed.team|lifecycle'),
    ('attck', 'MITRE ATT&CK labels', r'ATT&CK'),
    ('lateral', 'Infiltration and lateral movement', r'[Ll]ateral|[Ii]nfiltration'),
    ('bruteforce', 'Brute force', r'[Bb]rute.force'),
    ('web', 'Web attacks', r'[Ww]eb (attack|request|exploit)|WAF|HTTP request|web/QUIC attack'),
    ('spoofing', 'Spoofing and injection', r'[Ss]poof|[Ii]njection|[Mm]isbehavior'),
    ('jamming', 'Jamming', r'[Jj]amming'),
    ('fuzzing', 'Fuzzing', r'[Ff]uzz'),
    ('replay', 'Replay', r'[Rr]eplay'),
    ('timing', 'Timing (delayed messages)', r'[Dd]elayed message'),
    ('sybil', 'Sybil', r'[Ss]ybil'),
    ('exfiltration', 'Exfiltration and tunneling', r'[Ee]xfiltration|[Tt]unnel|covert'),
    ('scanning', 'Scanning', r'[Ss]canning|Nmap'),
    ('exploitation', 'Exploitation', r'[Ee]xploit|[Bb]uffer overflow|LSASS'),
]
# The attack families of the paper tables, as filter values of ATTACKS ("other" has none).
FAMILIES = {'bruteforce': ['bruteforce'], 'botnet-c2': ['botnet', 'c2'], 'dos': ['ddos'], 'exfiltration': ['exfiltration'],
            'lateral': ['lateral'], 'malware': ['malware'], 'scanning': ['scanning'], 'exploitation': ['exploitation'],
            'web': ['web'], 'other': [], 'attck': ['attck'],
            # the families of the automotive table
            'fuzzing': ['fuzzing'], 'spoofing': ['spoofing'], 'replay': ['replay'],
            # the families of the V2X table
            'falsification': ['spoofing'], 'timing': ['timing'], 'sybil': ['sybil'],
            # the families of the UAV table
            'injection': ['spoofing'],
            # the families of the encrypted traffic table
            'app': [], 'downgrade': []}
PROTOCOLS = [
    ('modbus', 'Modbus', r'Modbus'),
    ('dnp3', 'DNP3', r'DNP3'),
    ('iec104', 'IEC 60870-5-104', r'60870'),
    ('can', 'CAN bus', r'\bCAN\b'),
    ('v2x', 'V2X', r'V2X|VANET|VeReMi'),
    ('wifi', 'Wi-Fi (802.11)', r'Wi-Fi|802\.11|\bAWID'),
    ('lorawan', 'LoRaWAN', r'LoRaWAN'),
    ('6tisch', '6TiSCH', r'6TiSCH'),
    ('mqtt', 'MQTT', r'MQTT'),
    ('tls', 'TLS', r'\bTLS\b|HTTPS'),
    ('quic', 'QUIC and HTTP/3', r'QUIC|HTTP/3'),
    ('dns', 'DNS and DoH', r'\bDNS\b|DoH|DNS-over'),
    ('http', 'HTTP', r'HTTP(?!S)'),
    ('vpn', 'VPN and Tor', r'\bVPN\b|\bTor\b|Darknet'),
    ('5g', '5G', r'\b5G\b'),
    ('ssh', 'SSH', r'\bSSH\b'),
    ('ethernet', 'Automotive Ethernet', r'Ethernet'),
]
TOOLS = [
    ('pcap', 'PCAP and PCAPNG', r'PCAP|tcpdump'),
    ('netflow', 'NetFlow', r'NetFlow'),
    ('zeek', 'Zeek (Bro)', r'Zeek|\bBro\b'),
    ('argus', 'Argus', r'Argus|binetflow'),
    ('csv', 'CSV', r'CSV'),
    ('parquet', 'Parquet', r'Parquet'),
    ('ids', 'Snort and Suricata', r'Snort|Suricata'),
]


def matches(text, rules):
    return [key for key, _, pattern in rules if re.search(pattern, text)]


# Data that is not network traffic: the record needs a check of its traffic component.
NON_TRAFFIC = re.compile(r'telemetry|sensor|time series|APK|behavior|host', re.I)
# Hosts that list datasets collected by others: a discovery source, not the official release page.
INDEX_HOSTS = {'fkie-cad.github.io': 'COMIDDS index', 'github.com/xGoldy': 'NID datasets survey list',
               'www.netresec.com': 'NETRESEC index'}

# A record not yet in one of the paper tables: no category, no colour, only its free-text labels.
UNCLASSIFIED = ('none', 'Not yet in a paper table', r'')


def group(text, rules):
    return next(key for key, _, pattern in rules if re.search(pattern, text or ''))


def domain_of(rec):
    """The paper table of the record: the 17 categories (and their colours) come only from the tables."""
    return rec.get('category') or UNCLASSIFIED[0]


def formats_of(rec):
    text = ' '.join(rec.get('data') or [])
    return [key for key, _, pattern in FORMATS if re.search(pattern, text)]


def index_source(url):
    parsed = urlparse(url or '')
    for host, label in INDEX_HOSTS.items():
        if (parsed.netloc + parsed.path).startswith(host):
            return label
    return ''


def label_of(rules, key):
    return next(label for k, label, _ in rules + ([UNCLASSIFIED] if rules is DOMAINS else []) if k == key)


def enrich(records):
    """Adds the groups used by the filters and the family head of every record."""
    families = {}
    rated = ratings()
    for rec in records:
        rec['_rating'] = rated.get(rec['id'])
        rec['_domain'] = domain_of(rec)
        rec['_task'] = group(rec.get('task', ''), TASKS)
        rec['_formats'] = formats_of(rec)
        rec['_family'] = rec.get('family') or rec['name']
        rec['_index'] = index_source(rec.get('url'))
        rec['_mixed'] = bool(NON_TRAFFIC.search(' '.join(rec.get('data') or [])))
        rec['_ours'] = bool(rec.get('_ours'))
        families.setdefault(rec['_family'], []).append(rec)
    by_id = {rec['id']: rec for rec in records}
    for rec in records:
        rec['_children'] = []
    for rec in records:
        parents = [by_id[p] for p in rec.get('parents') or [] if p in by_id]
        if parents or rec.get('parents_text'):   # "parents_text": sources that are not catalogue records
            rec['derived_from'] = ', '.join([p['name'] for p in parents] +
                                            [t if isinstance(t, str) else t['name'] for t in rec.get('parents_text') or []])
        elif rec.get('derived'):   # marked as derived in its paper table, the source is not yet in the catalogue
            rec['derived_from'] = 'an earlier capture (not yet identified)'
        for p in parents:
            p['_children'].append(rec)
    for rec in records:
        rec['_children'].sort(key=lambda c: c.get('year') or '')
    for name, members in families.items():
        head = next((r for r in members if r['name'] == name), members[0])
        for rec in members:
            rec['_head'] = rec is head
            rec['_size'] = len(members)
            rec['_captures'] = []
        # the captures inside a family row of a paper table ("table_row": false) have no card of their own:
        # the card of the row lists them
        head['_captures'] = [r for r in members if not r.get('table_row', True)]
    return families


def our_records():
    """The datasets released by the Traffic group (data/datasets.json), listed first in the catalogue.

    They are benign mobile-app traffic with ground truth, eligible as reference traffic."""
    with open(site.DATA, encoding='utf-8') as f:
        datasets = json.load(f)['datasets']
    out = []
    for ds in datasets:
        cite = ds.get('citation') or {}
        link = next((l['url'] for l in cite.get('links', []) if l.get('label') in ('DOI', 'Article')), '')
        zen = ds.get('zenodo') or {}
        formats = [f.strip() for f in (ds.get('format') or '').split(',') if f.strip()]
        out.append({
            'id': ds['slug'], 'name': ds['name'], 'url': f'../datasets/{ds["slug"]}.html',
            'task': ('Generative AI app' if ds.get('genai') else 'Mobile-app') + ' traffic classification; benign reference traffic',
            'domain': ('Generative AI mobile apps' if ds.get('genai') else 'Mobile apps') + ' (Android)',
            'data': ['Labeled per-flow traffic'] + formats,
            'paper': {'cite': f'{cite.get("authors", "")}, {cite.get("venue", "")}'.strip(', '),
                      **({'url': link} if link else {})} if cite else None,
            'notes': (f'Released by the Traffic research group. {ds.get("summary", "")} Distributed on Zenodo'
                      + (f' (doi:{zen["doi"]}' if zen.get('doi') else ' (') + (f', {ds["size"]})' if ds.get('size') else ')') + '.'),
            '_ours': True,
        })
    return out


def all_records(data):
    # the group's own datasets are listed only with "group_datasets": true; an "excluded" record (its value is
    # the reason) stays in data/observatory.json, for the list of excluded records, but is not published
    return (our_records() if data.get('group_datasets') else []) + [r for r in data['records'] if not r.get('excluded')]


LAST_CHANGE = ''   # the day of the last change of the records, from the change log (set by build())


CHECKED = {}   # record id -> the day its record was last checked (set by observatory_page())


def last_checked(data, history):
    """The day each record was last checked against its sources: its own "checked" date, or the day of the last change
    of its record in the change log, or the day the whole catalogue was checked ("checked", else "snapshot")."""
    base = data.get('checked') or data['snapshot']
    out = {}
    for rec in all_records(data):
        days = [base, rec.get('checked') or ''] + [e['date'] for e in (history or {}).get(rec['id'], []) if e.get('date')]
        out[rec['id']] = max(days)
    return out


def day_text(day):
    d = date.fromisoformat(day)
    return f'{d.day} {d:%b %Y}'


def updated(data):
    """The date of the last update of the catalogue: "updated" (set by the site editor), the day of the last
    change of the records in the change log (any change, also made in the repository), or the reference list."""
    return date.fromisoformat(max(data.get('updated') or data['snapshot'], LAST_CHANGE))


# --------------------------------------------------------------------------
# "New" badge and the feature band of the home page
# --------------------------------------------------------------------------

FEATURE_START, FEATURE_END = '<!-- OBSERVATORY-FEATURE:START -->', '<!-- OBSERVATORY-FEATURE:END -->'
FEATURE_PAGES = ['index.html']


def load():
    with open(DATA, encoding='utf-8') as f:
        return json.load(f)


# The ratings and reviews of the datasets: data/observatory-reviews.json holds the published ones only
# (sent from the dialog of a dataset to the Apps Script, checked and published in the Reviews tab of the
# site editor). Each review: id, dataset, stars (0.5 to 5, by half stars), comment, first_name, last_name,
# affiliation, date, author (a short hash of the email, so that a new review of the same person replaces
# the old one; the email itself stays in the sheet).
REVIEWS = os.path.join(ROOT, 'data', 'observatory-reviews.json')


def load_reviews():
    try:
        with open(REVIEWS, encoding='utf-8') as f:
            return json.load(f).get('reviews', [])
    except (OSError, ValueError):
        return []


RATINGS = False   # set by observatory_page() from "ratings" in data/observatory.json: off hides stars, reviews and the filter


def ratings():
    """dataset id -> {avg, count, dist (5 to 1), reviews (newest first, public fields only)}"""
    if not RATINGS:
        return {}
    out = {}
    for r in sorted(load_reviews(), key=lambda r: r.get('date', ''), reverse=True):
        try:
            stars = float(r['stars'])
        except (KeyError, TypeError, ValueError):
            continue
        if not 0.5 <= stars <= 5:
            continue
        o = out.setdefault(r['dataset'], {'sum': 0, 'count': 0, 'dist': [0] * 5, 'reviews': []})
        o['sum'] += stars
        o['count'] += 1
        o['dist'][5 - max(1, int(stars))] += 1   # 4.5 counts as 4, 0.5 as 1
        o['reviews'].append({'stars': stars, 'comment': r.get('comment', ''), 'date': r.get('date', ''),
                             'name': ' '.join(x for x in (r.get('first_name'), r.get('last_name')) if x),
                             'affiliation': r.get('affiliation', '')})
    for o in out.values():
        o['avg'] = round(o.pop('sum') / o['count'], 1)
    return out


# What a record distributes (tab:domain of the paper), from its "artifact"
ARTIFACT_STEPS = [('pktder', 'Raw traces + processed records'), ('pkt', 'Raw traces only'),
                  ('der', 'Processed records only'), ('none', 'Neither (raw HTTP requests only)')]
# A line under the title of some filter groups
FACET_NOTES = {
    'artifacts': 'Raw traces: packet captures, or raw CAN/Ethernet frames and V2X messages for vehicular datasets. '
                 'Processed records: flows, logs or feature tables.',
    'format': 'A dataset can be distributed in several formats.',
}
RELEASE_STEPS = [('v1', 'v1.0'), ('after', 'Added after v1.0')]   # set by observatory_page() from the frozen releases
RATING_STEPS = [('4', '4 stars and up'), ('3', '3 stars and up'), ('2', '2 stars and up'), ('unrated', 'Not yet rated')]


def stars(value, label=''):
    """Five stars filled up to the value, by half stars (the average is rounded to the nearest half)."""
    shown = round((value or 0) * 2) / 2
    return f'<span class="obs-stars" style="--fill:{shown / 5 * 100:.0f}%" role="img" aria-label="{esc(label)}"></span>'


NEW_DAYS = 60   # a dataset marked "new_since" (YYYY-MM-DD) shows the NEW badge for two months


def new_until(rec):
    """The last day of the NEW badge of a record, or None (js/observatory.js hides the badge after it).
    Only a dataset released in the year it was added is marked NEW (one added in 2026 must be of 2026)."""
    if not rec.get('new_since'):
        return None
    years = re.findall(r'\d{4}', str(rec.get('year') or ''))
    if not years or years[0] != rec['new_since'][:4]:
        return None
    return (date.fromisoformat(rec['new_since']) + timedelta(days=NEW_DAYS)).isoformat()


def is_hidden(data=None):
    return bool((data or load()).get('hidden'))


def is_new(data=None):
    """The "New" badge is shown until the "new_until" date of data/observatory.json (included)."""
    until = (data or load()).get('new_until')
    return bool(until) and date.today() <= date.fromisoformat(until)


def new_badge(data=None):
    return '<span class="badge-new">New</span>' if is_new(data) else ''


def feature(prefix, data=None):
    """The band that presents the Observatory, with links relative to the page (prefix '' or '../')."""
    data = data or load()
    global IN_RELEASE
    records = all_records(data)
    if IN_RELEASE is None:
        IN_RELEASE = release_ids(data)
    snap = updated(data)
    # the datasets: the same number as the opening of the Observatory page (those of the release that can be obtained),
    # and the domains (paper tables) they cover
    rows = [r for r in records if is_dataset(r) and in_release(r) and r.get('access') != 'unavailable']
    facts = [('Datasets', counts(records)['release']), ('Domains', len({domain_of(r) for r in rows})),
             ('Last update', f'{snap.day} {snap:%b %Y}')]
    facts_html = '\n'.join(f'          <div><dt>{esc(t)}</dt><dd>{esc(str(v))}</dd></div>' for t, v in facts)
    # the fourth box: the paper of the Observatory ("arxiv" of "citation", a DOI or preprint link), "Coming soon" until then
    paper = (data.get('citation') or {}).get('arxiv') or ''
    paper_dd = (f'<a class="obs-feature-paper" href="{esc(paper)}" target="_blank" rel="noopener"><span>Read the paper</span> <span aria-hidden="true">↗</span></a>'
                if paper else '<span class="obs-feature-soon">Coming soon</span>')
    facts_html += f'\n          <div><dt>Paper</dt><dd>{paper_dd}</dd></div>'
    badge = new_badge(data)
    return f'''    <section class="obs-feature" aria-labelledby="obs-feature-title">
      <div class="container obs-feature-inner">
        <div class="obs-feature-copy">
          <p class="obs-feature-kicker">{esc(data['title'])}{badge}</p>
          <h2 id="obs-feature-title" class="obs-feature-title">{esc(data.get('feature_title') or data['title'])}</h2>
          <p class="obs-feature-text">{esc(data.get('feature_text') or data['lead'])}</p>
          <div class="hero-actions">
            <a href="{prefix}observatory/" class="btn btn-on-deep">Explore the Observatory</a>
            <a href="{prefix}observatory/#submit" class="btn btn-ghost-on-deep">Submit a dataset</a>
          </div>
        </div>
        <dl class="obs-feature-facts">
{facts_html}
        </dl>
      </div>
    </section>'''


def update_features(data):
    """Writes the band between the OBSERVATORY-FEATURE markers of the home page."""
    count = 0
    for rel in FEATURE_PAGES:
        path = os.path.join(ROOT, rel)
        with open(path, encoding='utf-8') as f:
            page = f.read()
        if FEATURE_START not in page:
            continue
        prefix = '../' * rel.count(os.sep)
        band = '' if is_hidden(data) else feature(prefix, data)
        updated = site.replace_block(page, FEATURE_START, FEATURE_END, band, '    ')
        if updated != page:
            with open(path, 'w', encoding='utf-8') as f:
                f.write(updated)
        count += 1
    return count


# --------------------------------------------------------------------------
# Page parts
# --------------------------------------------------------------------------

# Why a record marked "access": "unavailable" cannot be obtained (tab:excluded of the paper): its "status"
STATUS = {'withdrawn': ('Withdrawn', 'distributed in the past, no longer obtainable'),
          'not-released': ('Not yet released', 'announced by its authors, not yet published'),
          'not-published': ('Data not published', 'described in a paper whose data were never distributed')}


def frozen_releases(data):
    """The releases that have a frozen copy, oldest first: (version, ids of the records of that release)."""
    out = []
    for r in sorted(data.get('releases', []), key=lambda r: r['date']):
        path = os.path.join(OUT, 'releases', f'v{r["version"]}.json')
        if os.path.exists(path):
            with open(path, encoding='utf-8') as f:
                frozen = json.load(f)
            out.append((r['version'], {x['id'] for k in ('datasets', 'not_available', 'captures', 'records') for x in frozen.get(k, [])}))
    return out


def release_ids(data):
    """The ids of the records of the current (last frozen) release (None when there is none yet)."""
    global RELEASES
    RELEASES = frozen_releases(data)
    return RELEASES[-1][1] if RELEASES else None


IN_RELEASE = None   # set by observatory_page(): the ids of the current release
RELEASES = []       # set by release_ids(): (version, ids) of every frozen release, oldest first


def release_key(version):
    """The value of a release in the Release filter ("v1" for 1.0, kept for the links already shared)."""
    return 'v1' if version == '1.0' else f'v{version}'


def release_of(rec):
    """The release a record entered the catalogue in, None when it is not yet in a release."""
    return next((v for v, ids in RELEASES if rec['id'] in ids), None)


def is_dataset(rec):
    """A dataset of the paper tables: a row of a per-domain table (not a capture listed inside a family row)."""
    return bool(rec.get('table_row', True) and rec.get('category'))


def in_release(rec):
    return IN_RELEASE is None or rec['id'] in IN_RELEASE


def counts(records):
    """The datasets of the current release that can be obtained, those added since, and those not available."""
    rows = [r for r in records if is_dataset(r)]
    return {'release': sum(1 for r in rows if in_release(r) and r.get('access') != 'unavailable'),
            'added': sum(1 for r in rows if not in_release(r) and r.get('access') != 'unavailable'),
            'missing': sum(1 for r in rows if r.get('access') == 'unavailable')}


def available(records):
    """The records that can be obtained today: all but those withdrawn by their source or not yet released."""
    return sum(1 for r in records if r.get('access') != 'unavailable')


def facet_values(rec):
    """Every filter value of a record, as group:value (the groups of FACETS)."""
    about = ' '.join([rec['name'], rec.get('task', ''), rec.get('domain', '')])
    data = ' '.join(rec.get('data') or [])
    families = rec.get('attack_families')
    attacks = (sorted({v for f in families for v in FAMILIES[f]}, key=[k for k, *_ in ATTACKS].index)
               if families is not None else matches(about, ATTACKS))
    if (rec.get('classes') or {}).get('attck') and 'attck' not in attacks:   # labelled with MITRE ATT&CK tactics or techniques
        attacks = sorted(attacks + ['attck'], key=[k for k, *_ in ATTACKS].index)
    out = {'domain': [rec['_domain']], 'attack': attacks, 'protocol': matches(f'{about} {data}', PROTOCOLS),
           'task': [rec['_task']], 'format': rec['_formats'], 'tool': matches(data, TOOLS),
           # a record that cannot be obtained is filtered by why (its "status", under "Not available at release")
           'access': [rec.get('status') if rec.get('access') == 'unavailable' and rec.get('status') in STATUS
                      else rec.get('access') or 'open'],
           'acquisition': [rec['acquisition']] if rec.get('acquisition') else [], 'labeling': rec.get('labeling') or [],
           'source': ['ours' if rec['_ours'] else 'index' if rec['_index'] else 'official'],
           'modality': ['mixed' if rec['_mixed'] else 'traffic'], 'paper': ['yes' if rec.get('paper') else 'no'],
           'lineage': [v for v, ok in (('original', not rec.get('derived_from') and rec['_size'] == 1),
                                       ('derived', bool(rec.get('derived_from'))), ('member', rec['_size'] > 1)) if ok],
           'rating': ([k for k, _ in RATING_STEPS[:-1] if rec['_rating']['avg'] >= int(k)] if rec.get('_rating') else ['unrated']),
           # only the datasets that can be obtained are counted in a release (the others are under Access)
           'release': [] if rec.get('access') == 'unavailable' else [release_key(release_of(rec)) if release_of(rec) else 'after'],
           'artifacts': [representation_of(rec) or 'none'] if rec.get('artifact') else []}
    if not RATINGS:
        del out['rating']
    return ' '.join(f'{g}:{v}' for g, values in out.items() for v in values)


def ai_catalogue(data, records):
    """What the model knows: one line per family head (members are captures of the same family, not other datasets)."""
    lines = []
    for r in records:
        if not r['_head']:
            continue
        about = ' '.join([r['name'], r.get('task', ''), r.get('domain', '')])
        tags = [label_of(ATTACKS, v) for v in matches(about, ATTACKS)]
        tags += [label_of(PROTOCOLS, v) for v in matches(f'{about} {" ".join(r.get("data") or [])}', PROTOCOLS)]
        extra = [f'family of {r["_size"]} records' if r['_size'] > 1 else '',
                 f'derived from {r["derived_from"]}' if r.get('derived_from') else '',
                 'access on request' if r.get('access') == 'request' else '',
                 'released by the Traffic group' if r['_ours'] else '',
                 'not only network traffic' if r['_mixed'] else '',
                 ('tags: ' + ', '.join(tags)) if tags else '',
                 (r.get('notes') or '')[:160]]
        lines.append(' | '.join([r['id'], r['name'], r.get('domain', ''), r.get('task', ''),
                                 ', '.join(r.get('data') or []), '; '.join(e for e in extra if e)]))
    return {'snapshot': data['snapshot'],
            'columns': 'id | name | domain | security task | traffic data | notes',
            'ids': [r['id'] for r in records if r['_head']], 'text': '\n'.join(lines)}


ACCESS = {'open': 'Open', 'registration': 'Registration', 'request': 'On request',
          'restricted': 'Registration or request', 'undocumented': 'Not documented',
          'unavailable': 'Not available (withdrawn or not yet released)'}


def facets():
    """The filter groups: (key, title, [(value, label)], open by default)."""
    return [
        ('domain', 'Domain', [(k, label) for k, label, _ in DOMAINS], True),
        ('release', 'Release', RELEASE_STEPS, True),
        *([('rating', 'Rating', RATING_STEPS, True)] if RATINGS else []),
        ('attack', 'Attack type', [(k, label) for k, label, _ in ATTACKS], True),
        ('protocol', 'Protocol', [(k, label) for k, label, _ in PROTOCOLS], True),
        ('task', 'Security task', [(k, label) for k, label, _ in TASKS], False),
        ('artifacts', 'Distributed artifacts', ARTIFACT_STEPS, True),
        ('format', 'Formats', [(k, label) for k, label, _ in FORMATS], True),
        ('tool', 'File format and tools', [(k, label) for k, label, _ in TOOLS], False),
        ('access', 'Access', [(k, v) for k, v in ACCESS.items() if k != 'unavailable']
         + [(k, label) for k, (label, _) in STATUS.items()], False),
        ('acquisition', 'Acquisition', [('real', 'Real devices'), ('hybrid', 'Real and simulated devices'), ('emulated', 'Emulated or simulated'),
                                        ('mix', 'Merge of sources')], False),
        ('labeling', 'Labels', [('binary', 'Binary'), ('multiclass', 'Multiclass'), ('weak', 'Weak or heuristic'), ('multilabel', 'Multi-label'), ('none', 'No labels')], False),
        ('source', 'Source', [('ours', 'Released by the Traffic group'), ('official', 'Official page'), ('index', 'Secondary index')], True),
        ('modality', 'Modality', [('traffic', 'Network traffic only'), ('mixed', 'Mixed modality')], False),
        ('paper', 'Original publication', [('yes', 'Paper identified'), ('no', 'Not yet linked')], False),
        ('lineage', 'Lineage', [('original', 'Stand-alone dataset'), ('member', 'Part of a family'), ('derived', 'Derived dataset')], False),
    ]


FACET_TOP = 6   # values shown in a filter group before "Show all"


def facet_panel(records):
    counts = {}
    for r in records:
        for gv in r['_facets'].split():
            counts[gv] = counts.get(gv, 0) + 1
    groups = []
    for key, title, values, opened in facets():
        values = [(v, label) for v, label in values if counts.get(f'{key}:{v}')]
        # long groups show their most frequent values first, and only the first ones until "Show all"
        if len(values) > FACET_TOP and key != 'access':
            values.sort(key=lambda vl: (vl[0] == UNCLASSIFIED[0], -counts[f'{key}:{vl[0]}']))   # the records not yet in a table last
        options = '\n'.join(
            f'''                <label class="obs-facet{' is-extra' if i >= FACET_TOP else ''}"{f' data-domain="{esc(v)}"' if key == 'domain' else ''}><input type="checkbox" name="{key}" value="{esc(v)}">'''
            + (f'<span class="obs-dot" data-domain="{esc(v)}" aria-hidden="true"></span>' if key == 'domain' else '')
            + f'''<span class="obs-facet-label">{esc(label)}</span><span class="obs-facet-count">{counts[f"{key}:{v}"]}</span></label>'''
            for i, (v, label) in enumerate(values))
        if key == 'access' and any(v in STATUS for v, _ in values):
            # the reasons a record cannot be obtained, as sub-options under one heading
            first = next(v for v, _ in values if v in STATUS)
            options = options.replace(f'<label class="obs-facet"><input type="checkbox" name="access" value="{first}">',
                                      f'<p class="obs-facet-sub">Not available at release</p>\n'
                                      f'                <label class="obs-facet"><input type="checkbox" name="access" value="{first}">', 1)
            for v in STATUS:
                options = options.replace(f'<label class="obs-facet"><input type="checkbox" name="access" value="{v}">',
                                          f'<label class="obs-facet is-sub"><input type="checkbox" name="access" value="{v}">')
        more = (f'\n                <button type="button" class="obs-facet-more" aria-expanded="false" data-more="{len(values) - FACET_TOP}">'
                f'Show all {len(values)}</button>') if len(values) > FACET_TOP else ''
        if key == ('rating' if RATINGS else 'attack'):
            groups.append('{YEAR}')   # the Year filter right after the domains (and the ratings)
        groups.append(f'''            <details class="obs-facet-group"{' open' if opened else ''}>
              <summary{f' title="{esc(FACET_NOTES[key])}"' if key in FACET_NOTES else ''}>{esc(title)}<span class="obs-facet-active" data-active-count="{key}" hidden></span></summary>
              <div class="obs-facet-list">{f'''
                <p class="obs-facet-note">{esc(FACET_NOTES[key])}</p>''' if key in FACET_NOTES else ''}
{options}{more}
              </div>
            </details>''')
    return '\n'.join(groups).replace('{YEAR}', year_group(records))


MARK = ('<svg class="obs-engine-mark" viewBox="0 0 48 48" fill="none" stroke="currentColor" stroke-width="2" '
        'stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" focusable="false">'
        '<path d="M9 34a15 15 0 0 1 30 0Z"/><path d="M22 20v14M26 20v14" stroke-width="1.4"/>'
        '<path d="m27.5 27.2-13-13 2.8-2.8 13 13Z"/><path d="M6 40h36M12 34v6M36 34v6"/>'
        '<path d="M36 6l1 3 3 1-3 1-1 3-1-3-3-1 3-1Z" stroke-width="1.2"/></svg>')


def search_hint(data, records):
    if data.get('ai_endpoint'):
        return 'Search datasets, or describe what you need: “labelled Modbus attacks as PCAP”…'
    return 'Search datasets by name, author, institution, protocol, attack…'


def ai_attrs(data):
    return f' data-ai="{esc(data["ai_endpoint"])}"' if data.get('ai_endpoint') else ''


def ai_modes(data):
    """Search or chat: two modes of the same bar, shown only with the AI web app."""
    if not data.get('ai_endpoint'):
        return ''
    return '''        <div class="obs-modes" role="group" aria-label="How to search">
          <button type="button" class="obs-mode" data-mode="search" aria-pressed="true"><span class="obs-ai-spark" aria-hidden="true">✦</span> AI-assisted search</button>
          <button type="button" class="obs-mode" data-mode="chat" aria-pressed="false">Chat with the assistant</button>
        </div>
'''


def ai_chat(data):
    if not data.get('ai_endpoint'):
        return ''
    return '''        <section class="obs-chat" id="obs-chat" aria-label="Chat with the Observatory assistant" hidden>
          <div class="obs-chat-log" id="obs-chat-log" aria-live="polite">
            <div class="obs-msg obs-msg-bot"><p>Tell me what you need the data for: the attack or task, the network domain, the format you can work with. I will suggest datasets from the Observatory catalogue and say why each one fits.</p></div>
          </div>
          <form class="obs-chat-form" id="obs-chat-form">
            <label for="obs-chat-q" class="visually-hidden">Your message</label>
            <textarea id="obs-chat-q" rows="2" maxlength="1500" placeholder="e.g. I need a dataset to train an IDS for IoT botnets, with labelled flows I can use without registration"></textarea>
            <button type="submit" class="btn btn-primary">Send</button>
          </form>
          <p class="obs-chat-foot"><button type="button" class="pub-clear" id="obs-chat-new">New conversation</button><span>Answers are generated by a Llama model from the catalogue records: check the source before using a dataset.</span></p>
        </section>
'''


def citation(data):
    """The paper to cite for the Observatory ("citation" of data/observatory.json), next to the submit call:
    the request to cite it, then the paper (title, authors), a Paper link once "arxiv" holds a DOI or preprint
    address, and the BibTeX entry ("bibtex_entry"), shown and copied from its button."""
    cite = data.get('citation')
    if not cite:
        return ''
    paper = cite.get('arxiv') or ''
    links = (f'<a href="{esc(paper)}" target="_blank" rel="noopener">Paper</a>' if paper and not paper.startswith('#') else '')
    bib = cite.get('bibtex_entry') or ''
    if bib:
        links += ('<button type="button" class="obs-cite-bib" aria-expanded="false" aria-controls="obs-bibtex">BibTeX</button>')
    box = (f'''
              <div class="obs-bibtex" id="obs-bibtex" hidden>
                <pre><code>{esc(bib)}</code></pre>
                <button type="button" class="obs-bibtex-copy">Copy</button>
              </div>''' if bib else '')
    return f'''          <div class="obs-cite">
            <p class="obs-cite-kicker">Cite this work</p>
            {f'<p class="obs-cite-ask">{esc(cite["request"])}</p>' if cite.get('request') else ''}
            <div class="obs-cite-ref">
              <p class="obs-cite-title">{esc(cite['title'])}</p>
              <p class="obs-cite-by">{esc(', '.join(cite['authors']))} · {esc(cite['affiliation'])}</p>
              {f'<p class="obs-cite-links">{links}</p>' if links else ''}{box}
            </div>
          </div>
'''


def current_version(data):
    releases = sorted(data.get('releases', []), key=lambda r: r['date'])
    return releases[-1]['version'] if releases else ''


def version_link(data):
    """The current release in the numbers of the opening, linked to the change log."""
    v = current_version(data)
    if not v:
        return ''
    return ('\n          <li><a class="obs-version" href="changelog.html" title="What changed in each release">'
            f'release <strong>v{esc(v)}</strong></a></li>')


CHANGE_KINDS = {'added': 'Added', 'corrected': 'Correction', 'removed': 'Removed', 'withdrawn': 'Withdrawn', 'changed': 'Changed'}
SOURCES = {'editor': 'Site editor', 'repository': 'Repository'}


def nice_date(day):
    d = date.fromisoformat(day)
    return f'{d.day} {d:%b %Y}'


def changelog_change(c):
    name = esc(c['name'])
    if c['kind'] != 'removed':
        name = f'<a href="index.html?q={esc(quote(c["name"]))}#catalogue">{name}</a>'
    detail = ''
    if c['kind'] in ('changed', 'withdrawn'):
        detail = '<ul class="obs-log-fields">' + ''.join(
            f'<li><span class="obs-log-field">{esc(f["field"])}</span> revised</li>' if f.get('revised') else
            f'<li><span class="obs-log-field">{esc(f["field"])}</span> <del>{esc(f["old"])}</del> '
            f'<span aria-hidden="true">→</span><span class="visually-hidden">changed to</span> <ins>{esc(f["new"])}</ins></li>'
            for f in c['fields']) + '</ul>'
    elif c['kind'] in ('removed', 'corrected') and c.get('reason'):
        detail = f'<p class="obs-log-reason">{esc(c["reason"])}</p>'
    return (f'<li class="obs-log-change obs-log-{c["kind"]}"><span class="obs-log-kind">{CHANGE_KINDS[c["kind"]]}</span> '
            f'{name}{detail}</li>')


def changelog_entry(e):
    meta = (f'<time datetime="{e["date"]}">{nice_date(e["date"])}</time> · '
            f'<span class="obs-log-source obs-log-source-{e["source"]}">{SOURCES[e["source"]]}</span> · '
            f'<code>{esc(e["commit"])}</code>')
    changes = ''.join(changelog_change(c) for c in e['changes'])
    return (f'            <li class="obs-log-entry" id="c-{esc(e["commit"])}">\n'
            f'              <p class="obs-log-meta">{meta}</p>\n'
            f'              <ul class="obs-log-changes">{changes}</ul>\n'
            f'            </li>')


def changelog_release(r, since):
    n = sum(len(e['changes']) for e in r['entries'])
    if r.get('unreleased'):
        head = f'Unreleased <span class="obs-log-next">next: v{esc(r["version"])}</span>'
        sub = f'{n} change{"s" if n != 1 else ""} since the last release, not yet part of a release.'
    else:
        head = f'v{esc(r["version"])} <span class="obs-log-date">{nice_date(r["date"])}</span>'
        sub = esc(r.get('summary', ''))
        if os.path.exists(os.path.join(OUT, 'releases', f'v{r["version"]}.json')):
            sub += (f' <a class="obs-log-frozen" href="releases/v{esc(r["version"])}.json" download>'
                    f'Catalogue at this release (JSON)</a>')
    aligned = [e for e in r['entries'] if e.get('aligned')]
    if aligned:
        rest = [e for e in r['entries'] if not e.get('aligned')]
        body = '\n'.join(changelog_entry(e) for e in reversed(rest))
        body += (('\n' if body else '') +
                 f'            <li class="obs-log-aligned">\n'
                 f'              <h3 class="obs-log-subtitle">Website aligned with release v{esc(r["version"])}</h3>\n'
                 f'              <p class="obs-log-aligned-lead">The following commits brought the website in line with the catalogue of '
                 f'release v{esc(r["version"])} ({nice_date(r["date"])}) as documented in the paper; they do not change the release.</p>\n'
                 f'              <ol class="obs-log-entries">\n' + '\n'.join(changelog_entry(e) for e in reversed(aligned)) +
                 '\n              </ol>\n            </li>')
    elif r['entries']:
        body = '\n'.join(changelog_entry(e) for e in reversed(r['entries']))
    elif r['date'] < since:
        body = f'            <li class="obs-log-empty">Changes are logged from {nice_date(since)}: earlier changes are not listed.</li>'
    else:
        body = '            <li class="obs-log-empty">No change to the catalogue.</li>'
    return (f'        <section class="obs-log-release" id="v{esc(r["version"])}">\n'
            f'          <h2 class="obs-log-title">{head}</h2>\n'
            f'          <p class="obs-log-summary">{sub}</p>\n'
            f'          <ol class="obs-log-entries">\n{body}\n          </ol>\n'
            f'        </section>')


def changelog_page(data, log):
    """observatory/changelog.html: the releases and the changes of each, read from git (observatory_changelog)."""
    hero = site.hero([('Datasets', None), (data['title'], 'index.html'), ('Changelog', None)], 'Changelog',
                     'Every change to the catalogue, release by release: datasets added or removed, and the fields '
                     'corrected in each record, with their old and new values.')
    releases = '\n'.join(changelog_release(r, log['since']) for r in log['releases'])
    main = f'''{hero}

    <section class="section page-body">
      <div class="container obs-log">
        <div class="prose obs-log-rules">
          <p>Each release is a dated state of the catalogue that can be cited. Changes are collected under <strong>Unreleased</strong> until the next release, whose number depends on what changed:</p>
          <ul>
            <li><strong>Patch</strong> (e.g. 1.0.1): corrections to existing records only.</li>
            <li><strong>Minor</strong> (e.g. 1.1): datasets added to or removed from the catalogue.</li>
            <li><strong>Major</strong> (e.g. 2.0): a change of the taxonomy, such as a new axis, domain or vocabulary.</li>
          </ul>
          <p>Each change shows whether it was made in the site editor or directly in the repository, and its commit. A dataset whose source stops distributing it stays in the catalogue, marked <strong>Withdrawn</strong>.</p>
          <p>Every release is frozen as a copy of the catalogue at its date, and every dataset keeps its own dated history in its card: two works that cite the same dataset can be compared on the state of its record at the date or release each of them used.</p>
        </div>
{releases}
      </div>
    </section>'''
    page = site.frame(f'Changelog | {data["title"]} | Traffic',
                      'Changes to the Cybersecurity Dataset Observatory, release by release.', main, 'observatory')
    if data.get('noindex', is_hidden(data)):
        page = page.replace('<meta name="viewport"', '<meta name="robots" content="noindex, nofollow">\n  <meta name="viewport"', 1)
    page = with_feedback(page, data)
    page = seo_head(page, data, OBS_URL + 'changelog.html', f'Changelog | {data["title"]}',
                    'Changes to the Cybersecurity Dataset Observatory, release by release, with a frozen copy of the catalogue at each release.')
    return re.sub(r'\n  <script src="\.\./js/datasets\.js(?:\?v=[0-9a-f]*)?" defer></script>', '', page, count=1)


# --------------------------------------------------------------------------
# FAQ page
# --------------------------------------------------------------------------

# Datasets whose attack traffic is adversarial or built to evade detection, as their own records describe it
# (AdDDoSDN: "adversarial attacks"; DNSTunnel2026: tunnelling "under several adversarial scenarios"; SIP Dataset:
# "fuzzing, evasion and semantic exploitation"). The other lists of the FAQ are computed from the fields.
ADVERSARIAL = ['adddosdn', 'dnstunnel2026', 'sip-dataset-gorbatov']
ARTIFACT_TEXT = {'PCAP': 'packet captures', 'PCAP + derived': 'packet captures and derived records',
                 'Derived only': 'derived records', 'Bus / V2X msgs': 'bus or V2X message traces',
                 'Bus / V2X msgs + derived': 'bus message traces and derived records'}


def faq_items(data, records):
    """The questions of observatory/faq.html: (question, direct answer, more), from the available datasets.

    The answer is one paragraph that stands on its own; "more" is HTML (lists, notes) where the links to the
    catalogue start with {base}: './' on the page, the address of the catalogue in the structured data."""
    rows = [r for r in records if is_dataset(r) and r.get('access') != 'unavailable']
    total = len(rows)
    first = lambda r: (year_span(r) or (0, 0))[0]
    pcap = lambda r: 'PCAP' in (r.get('representation') or '')
    domain = lambda key: [r for r in rows if r['category'] == key]
    newest = lambda rs: sorted(rs, key=lambda r: (-first(r), r['name'].lower()))
    n_domains = len({r['category'] for r in rows})

    def line(r, detail=None):
        what = detail if detail is not None else r.get('task') or ''
        art = ARTIFACT_TEXT.get(r.get('representation') or '')
        tail = '; '.join(t for t in (what, art) if t)
        return (f'<li><a href="{{base}}?q={quote(r["name"])}#catalogue">{esc(r["name"])}</a>'
                f'{f" ({esc(r["year"])})" if r.get("year") else ""}{f": {esc(tail)}" if tail else ""}</li>')

    def items(rs, detail=None):
        return '<ul>' + ''.join(line(r, detail(r) if detail else None) for r in rs) + '</ul>'

    def part(title, rs, detail=None):
        return f'<p><strong>{esc(title)}</strong></p>' + items(rs, detail)

    out = []

    # 1. packet captures
    with_pcap = [r for r in rows if pcap(r)]
    both = sum(1 for r in with_pcap if r['representation'] == 'PCAP + derived')
    last = max(first(r) for r in with_pcap)
    latest = newest([r for r in with_pcap if first(r) == last])
    out.append((
        'Which network security datasets include raw PCAP files?',
        f'Of the {total} datasets available in the Cybersecurity Dataset Observatory, {len(with_pcap)} distribute raw packet '
        f'captures (PCAP or PCAPNG files): {both} together with derived flow or feature tables, {len(with_pcap) - both} as '
        f'captures only. They cover {len({r["category"] for r in with_pcap})} of the {n_domains} application domains of the '
        f'catalogue. The {len(latest)} released in {last} are listed below.',
        items(latest, lambda r: label_of(DOMAINS, r['category']))
        + '<p>To list them all, filter the catalogue by <a href="{base}?artifacts=pkt,pktder#catalogue">distributed '
          'artifacts</a>; that filter also includes the in-vehicle bus and V2X message traces.</p>'))

    # 2. recent datasets
    end = updated(data).year
    start = end - 2
    recent = [r for r in rows if first(r) >= start]
    by_year = {y: sum(1 for r in recent if first(r) == y) for y in range(start, end + 1)}
    per_domain = sorted({r['category'] for r in recent}, key=lambda k: (-sum(1 for r in recent if r['category'] == k), label_of(DOMAINS, k)))
    count = lambda k: sum(1 for r in recent if r['category'] == k)
    out.append((
        f'What are the most recent network intrusion datasets ({start}–{end})?',
        f'The Cybersecurity Dataset Observatory lists {len(recent)} available datasets first released between {start} and {end}: '
        + ', '.join(f'{n} in {y}' for y, n in list(by_year.items())[:-1]) + f' and {by_year[end]} in {end}. '
        f'{sum(1 for r in recent if pcap(r))} of them include raw packet captures. The largest groups are '
        f'{label_of(DOMAINS, per_domain[0])} ({count(per_domain[0])}) and {label_of(DOMAINS, per_domain[1])} ({count(per_domain[1])}); '
        'the list below gives every domain.',
        '<ul>' + ''.join(f'<li><a href="{{base}}?domain={k}&amp;year={start}-{end}#catalogue">{esc(label_of(DOMAINS, k))}</a>: '
                         f'{count(k)} dataset{"s" if count(k) != 1 else ""}</li>' for k in per_domain) + '</ul>'))

    # 3. encrypted and adversarial traffic
    enc = newest(domain('encrypted'))
    adv = newest([r for r in rows if r['id'] in ADVERSARIAL])
    out.append((
        'Which datasets provide labeled encrypted or adversarial network traffic?',
        f'The Encrypted traffic domain of the Cybersecurity Dataset Observatory holds {len(enc)} labelled datasets of TLS, QUIC, '
        'VPN, Tor and darknet traffic, for encrypted malware and command-and-control detection, darknet classification and '
        f'application or OS identification. For adversarial traffic, {len(adv)} datasets include attacks designed to evade '
        'detection: ' + ', '.join(r['name'] for r in adv[:-1]) + f' and {adv[-1]["name"]}.',
        part('Encrypted traffic', enc) + part('Adversarial and evasive attacks', adv)))

    # 4. IoT and IoMT
    iot = domain('iot')
    iomt = newest([r for r in iot if re.search(r'IoMT|IoHT', f'{r.get("domain", "")} {r.get("task", "")}')])
    iot_new = newest([r for r in iot if pcap(r) and first(r) >= end - 1 and r not in iomt])
    out.append((
        'Which IoT and IoMT network traffic datasets are available for intrusion detection?',
        f'The IoT, IIoT and IoMT domain of the Cybersecurity Dataset Observatory holds {len(iot)} available datasets, from '
        'smart-home, MQTT, Z-Wave and ZigBee networks to industrial IoT, robots and EV charging stations. '
        f'{len(iomt)} of them cover the Internet of Medical Things (IoMT) and {sum(1 for r in iot if pcap(r))} include raw packet '
        f'captures. Below: the IoMT datasets and the IoT datasets with packet captures released since {end - 1}.',
        part('Internet of Medical Things (IoMT)', iomt)
        + part(f'IoT and IIoT datasets with packet captures, {end - 1}–{end}', iot_new)
        + '<p>All of them: <a href="{base}?domain=iot#catalogue">the IoT, IIoT and IoMT domain</a> of the catalogue.</p>'))

    # 5. vehicular networks
    car, v2x = newest(domain('automotive')), newest(domain('v2x'))
    out.append((
        'Which datasets cover vehicular networks and CAN bus attacks?',
        f'The Cybersecurity Dataset Observatory lists {len(car)} in-vehicle network datasets and {len(v2x)} vehicular V2X '
        'datasets. The in-vehicle datasets record CAN, CAN-FD and SAE J1939 bus traffic or automotive Ethernet (AVTP, SOME/IP) '
        'with attacks such as DoS, fuzzing, spoofing and replay; the V2X datasets hold message logs, generated in simulation, '
        'for misbehavior detection.',
        part('In-vehicle networks (CAN, CAN-FD, automotive Ethernet)', car, lambda r: r.get('domain', ''))
        + part('Vehicular V2X', v2x)))

    # 6. industrial control systems
    ics = domain('industrial')
    ics_pcap = newest([r for r in ics if pcap(r)])
    out.append((
        'Which datasets cover ICS and SCADA industrial network traffic?',
        f'The ICS and OT domain of the Cybersecurity Dataset Observatory holds {len(ics)} available datasets of industrial '
        'control traffic, with protocols such as Modbus, DNP3, IEC 60870-5-104, IEC 61850 (GOOSE, MMS), S7comm, OPC UA and KNX, '
        f'from water, power-grid, substation and factory testbeds. {len(ics_pcap)} of them distribute raw packet captures; '
        'they are listed below.',
        items(ics_pcap, lambda r: r.get('domain', ''))
        + '<p>All of them: <a href="{base}?domain=industrial#catalogue">the ICS and OT domain</a> of the catalogue.</p>'))

    # 7. wireless, 5G and UAV
    wl, g5, uav = newest(domain('wireless')), newest(domain('5g')), newest(domain('uav'))
    radio = wl + g5 + uav
    out.append((
        'Which datasets cover Wi-Fi, wireless and 5G network security?',
        f'The Cybersecurity Dataset Observatory lists {len(wl)} wireless and LPWAN datasets (Wi-Fi 802.11, including WPA2 '
        f'Enterprise and WPA3, LoRaWAN and wireless sensor networks), {len(g5)} datasets of 5G networks, mostly of the mobile core and '
        f'O-RAN, and {len(uav)} datasets of UAV and drone networks. {sum(1 for r in radio if pcap(r))} of these {len(radio)} '
        'datasets include raw packet captures.',
        part('Wi-Fi, LoRaWAN and wireless sensor networks', wl, lambda r: r.get('domain', ''))
        + part('5G and mobile core', g5, lambda r: r.get('domain', ''))
        + part('UAV and drones', uav)))

    # 8. selection
    out.append((
        'How are datasets selected and included in the Observatory?',
        'A dataset is included when it distributes recorded network communications (packet captures, flow records, wireless '
        'frames, CAN or V2X messages, protocol logs) or features derived from them. Host-only telemetry, malware binaries and '
        'sensor time series without network traffic are not eligible. Each record links the official distribution source '
        'and, where identified, the original paper.',
        '<ul><li>Datasets are recorded at the level of the release and its distributed artifacts: the same name can refer to '
        'different releases, captures and derived feature tables.</li>'
        '<li>Every submission is reviewed against the eligibility criterion before it is added.</li>'
        '<li>The catalogue is published in dated releases; a dataset whose source stops distributing it stays in the catalogue, '
        'marked Withdrawn. See the <a href="{base}changelog.html">changelog</a>.</li></ul>'))

    # 9. submissions
    out.append((
        'How can I suggest a new dataset for the Observatory?',
        'Use the Submit your dataset form on the Observatory page. It accepts datasets you have released yourself, datasets by '
        'others that are missing from the catalogue, and corrections to the record of a listed dataset. Every submission is '
        'reviewed against the eligibility criterion before it is added, and every applied correction is listed in the changelog.',
        '<p><a href="{base}#submit">Submit a dataset or a correction</a></p>'))

    # 10. citation
    cite = data.get('citation') or {}
    if cite.get('title') and cite.get('arxiv'):
        names = cite['authors']
        by = ', '.join(names[:-1]) + f' and {names[-1]}' if len(names) > 1 else names[0]
        arxiv = cite['arxiv'].rstrip('/').rsplit('/', 1)[-1]
        year = re.search(r'year=\{(\d{4})\}', cite.get('bibtex_entry') or '')
        out.append((
            'How do I cite the Cybersecurity Dataset Observatory?',
            f'Cite the paper that presents it: {by}, “{cite["title"]}”, arXiv:{arxiv}{f" ({year.group(1)})" if year else ""}. To refer to the '
            f'catalogue at a given date, also give the release you used (currently v{current_version(data)}): every release is '
            'frozen as a copy of the catalogue and listed in the changelog.',
            f'<p><a href="{esc(cite["arxiv"])}" rel="noopener">{esc(cite["arxiv"])}</a></p>'
            + (f'<pre><code>{esc(cite["bibtex_entry"])}</code></pre>' if cite.get('bibtex_entry') else '')))
    return out


def faq_structured(items):
    """schema.org FAQPage: the same questions and answers as the page (the links absolute, the BibTeX as plain text)."""
    def answer(text, more):
        more = more.replace('{base}', OBS_URL)
        more = re.sub(r'<pre><code>(.*?)</code></pre>', lambda m: '<p>' + m.group(1).replace('\n', '<br>') + '</p>', more, flags=re.S)
        return f'<p>{esc(text)}</p>{more}'
    return {'@context': 'https://schema.org', '@type': 'FAQPage', 'url': OBS_URL + 'faq.html', 'inLanguage': 'en',
            'mainEntity': [{'@type': 'Question', 'name': q,
                            'acceptedAnswer': {'@type': 'Answer', 'text': answer(text, more)}} for q, text, more in items]}


def faq_page(data, records):
    """observatory/faq.html: questions a researcher asks about network-security datasets, answered from the catalogue."""
    items = faq_items(data, records)
    day = updated(data)
    title = 'Frequently Asked Questions about Network Security Datasets'
    hero = site.hero([('Datasets', None), (data['title'], 'index.html'), ('FAQ', None)], title,
                     'Direct answers from the Cybersecurity Dataset Observatory: which network-traffic datasets include packet '
                     'captures, cover IoT, industrial, vehicular or 5G networks, and how the catalogue is built and cited.')
    toc = '\n'.join(f'            <li><a href="#q{i}">{esc(q)}</a></li>' for i, (q, _, _) in enumerate(items, 1))
    body = '\n'.join(f'''          <h2 id="q{i}">{esc(q)}</h2>
          <p>{esc(text)}</p>
          {more.replace('{base}', './')}''' for i, (q, text, more) in enumerate(items, 1))
    main = f'''{hero}

    <section class="section page-body">
      <div class="container">
        <div class="prose obs-faq">
          <p><strong>Last updated:</strong> <time datetime="{day.isoformat()}">{day:%B %Y}</time> · catalogue release <a href="changelog.html">v{esc(current_version(data))}</a></p>
          <ol>
{toc}
          </ol>
{body}
        </div>
      </div>
    </section>'''
    page = site.frame(f'FAQ: Network Security Datasets | {data["title"]}',
                      'Answers about network-traffic datasets for AI in cybersecurity: which include PCAP files, the most recent '
                      'intrusion datasets, IoT, ICS, vehicular and 5G datasets, how they are selected and how to cite them.',
                      main, 'observatory')
    if data.get('noindex', is_hidden(data)):
        page = page.replace('<meta name="viewport"', '<meta name="robots" content="noindex, nofollow">\n  <meta name="viewport"', 1)
    page = with_feedback(page, data)
    page = seo_head(page, data, OBS_URL + 'faq.html', f'{title} | {data["title"]}',
                    'Direct answers about network-traffic datasets for AI in cybersecurity, from the Cybersecurity Dataset Observatory.',
                    faq_structured(items))
    return re.sub(r'\n  <script src="\.\./js/datasets\.js(?:\?v=[0-9a-f]*)?" defer></script>', '', page, count=1)


OBS_URL ='https://traffic-arclab.github.io/observatory/'
OG_IMAGE = 'https://traffic-arclab.github.io/images/observatory-og.png'   # 1200x630, the preview of a shared link


def seo_head(page, data, url, title, description, catalogue=None):
    """The address of the page for search engines (canonical), the preview of a shared link (Open Graph,
    Twitter card) and, on the catalogue page, its description for Google Dataset Search (schema.org)."""
    tags = [f'<link rel="canonical" href="{esc(url)}">',
            '<meta property="og:type" content="website">',
            '<meta property="og:site_name" content="Traffic Research Group, University of Napoli Federico II">',
            f'<meta property="og:title" content="{esc(title)}">',
            f'<meta property="og:description" content="{esc(description)}">',
            f'<meta property="og:url" content="{esc(url)}">',
            f'<meta property="og:image" content="{OG_IMAGE}">',
            '<meta property="og:image:width" content="1200">', '<meta property="og:image:height" content="630">',
            f'<meta property="og:image:alt" content="{esc(data["title"])}: {esc(data.get("tagline", ""))}">',
            '<meta name="twitter:card" content="summary_large_image">']
    if catalogue:
        text = json.dumps(catalogue, ensure_ascii=False, separators=(',', ':')).replace('</', '<\\/')
        tags.append(f'<script type="application/ld+json">{text}</script>')
    return page.replace('</head>', ''.join(f'  {t}\n' for t in tags) + '</head>', 1)


def dataset_description(rec):
    """A description of at least 50 characters, as Google Dataset Search asks: a sentence from the fields, then the notes."""
    domain = label_of(DOMAINS, rec['_domain']) if rec.get('_domain') else ''
    task = rec.get('task') or 'security analysis'
    task = task[0].lower() + task[1:] if task[1:2].islower() else task   # "Intrusion detection" -> "intrusion…", "IDS…" stays
    made = (f'{rec["name"]}: network-traffic dataset for {task}'
            + (f' ({domain})' if domain else '') + (f', released in {rec["year"]}' if rec.get('year') else '') + '.')
    notes = (rec.get('notes') or '').strip()
    return (made + (' ' + notes if notes else ''))[:5000]


def structured_data(data, records):
    """schema.org DataCatalog of the Observatory, with one Dataset per available dataset of the catalogue
    (the same datasets counted in the opening of the page)."""
    rows = [r for r in records if is_dataset(r) and r.get('access') != 'unavailable']
    cite = data.get('citation') or {}
    datasets = []
    for r in rows:
        item = {'@type': 'Dataset', 'name': r['name'], 'description': dataset_description(r),
                'url': f'{OBS_URL}?q={quote(r["name"])}#catalogue',
                'keywords': [k for k in (label_of(DOMAINS, r['_domain']) if r.get('_domain') else '', r.get('task'),
                                         'network traffic', 'cybersecurity') if k]}
        if (r.get('url') or '').startswith('http'):
            item['sameAs'] = r['url']
        if r.get('aliases'):
            item['alternateName'] = r['aliases']
        paper = r.get('paper') or {}
        if paper.get('doi'):
            item['citation'] = f'https://doi.org/{paper["doi"]}'
        elif paper.get('url'):
            item['citation'] = paper['url']
        if not r.get('access'):
            item['isAccessibleForFree'] = True
        datasets.append(item)
    out = {'@context': 'https://schema.org', '@type': 'DataCatalog', 'name': data['title'],
           'alternateName': 'Dataset Observatory', 'description': data.get('description') or data['lead'],
           'url': OBS_URL, 'inLanguage': 'en', 'image': OG_IMAGE,
           'version': current_version(data), 'dateModified': updated(data).isoformat(),
           'keywords': ['cybersecurity datasets', 'network traffic datasets', 'intrusion detection', 'AI for cybersecurity'],
           'creator': {'@type': 'Organization', 'name': 'Traffic Research Group, University of Napoli Federico II',
                       'url': 'https://traffic-arclab.github.io/'},
           'dataset': datasets}
    if cite.get('arxiv'):
        out['citation'] = cite['arxiv']
    return out


def with_feedback(page, data):
    """The footer of the Observatory pages: under the group contact, an invitation to send feedback on the Observatory,
    by email to "to" with the addresses of "cc" in copy."""
    fb = data.get('feedback') or {}
    if not fb.get('to'):
        return page
    query = '&'.join(f'{k}={quote(v, safe="@,")}' for k, v in (('cc', ','.join(fb.get('cc') or [])), ('subject', fb.get('subject', ''))) if v)
    href = f'mailto:{fb["to"]["email"]}' + (f'?{query}' if query else '')
    line = (f'\n        <p class="footer-feedback"><a href="{esc(href)}"><strong>Please leave your feedback!</strong></a> '
            f'Missing features, unclear descriptions or problems with the website: help us improve the Observatory.</p>'
            f'\n        <p class="footer-feedback"><a href="faq.html"><strong>Frequently asked questions</strong></a> '
            f'about the Observatory and its network-traffic datasets.</p>')
    return re.sub(r'(<p class="footer-heading">Contact</p>.*?</p>)', lambda m: m.group(1) + line, page, count=1, flags=re.S)


def opening_counts(data, records):
    """The numbers of the opening: the datasets of the release, those added since, and those not available."""
    n = counts(records)
    out = [f'          <li><strong>{n["release"]}</strong> datasets</li>']
    if n['added']:
        out.append(f'          <li><a href="?release=after#catalogue"><strong>{n["added"]}</strong> added since</a></li>')
    return '\n'.join(out)


def engine(data, records, families):
    """The opening of the page: a search engine home, on a night sky with the observatory drawing."""
    cite = citation(data)
    return f'''    <section class="obs-engine" aria-labelledby="obs-engine-title">
      <div class="container obs-engine-inner">
        <button type="button" class="obs-bell-corner" data-subscribe title="Stay updated: get an email when new datasets of your domains are added">
          <span class="obs-bell-btn">{BELL}</span><span class="obs-bell-caption">Stay updated</span></button>
        <a class="obs-bell-corner obs-faq-corner" href="faq.html" title="Frequently asked questions about the datasets and the Observatory">
          <span class="obs-bell-btn obs-faq-mark" aria-hidden="true">?</span><span class="obs-bell-caption">FAQ</span></a>
        <h1 id="obs-engine-title" class="obs-engine-title">{MARK}<span>{esc(data['title'])}</span></h1>
        <p class="obs-engine-tagline">{esc(data.get('tagline') or data['lead'])}</p>
        {f'<p class="obs-engine-desc">{esc(data["description"])}</p>' if data.get('description') else ''}
{ai_modes(data)}        <form class="obs-search" role="search" action="#catalogue" id="obs-search-form"{ai_attrs(data)}>
          <label for="obs-q" class="visually-hidden">Search the catalogue</label>
          <input type="search" id="obs-q" name="q" placeholder="{search_hint(data, records)}" data-short-placeholder="Name, protocol, attack…" autocomplete="off" spellcheck="false" maxlength="500">
          <button type="submit" class="btn btn-primary">Search</button>
        </form>
{ai_chat(data)}
        <ul class="obs-engine-stats" aria-label="The catalogue in numbers">
{opening_counts(data, records)}
          <li>last update <strong>{updated(data).day} {updated(data):%b %Y}</strong></li>{version_link(data)}
        </ul>
        <div class="obs-engine-foot">
{cite}          <div class="obs-engine-submit">
            <p><strong>Have you released a network-traffic dataset?</strong><br>Propose it for the Observatory, or tell us about one that is missing.</p>
            <a href="#submit" class="btn btn-gold"><span aria-hidden="true">+</span> Submit your dataset</a>
          </div>
        </div>
      </div>
    </section>'''


def domain_pills(key, text):
    """The category (one of the 17 paper tables of DOMAINS) as a filled pill, then all the labels of the
    free-text domain ("LoRaWAN;wireless IoT", "Encrypted / VPN traffic") as one light pill each."""
    category = '' if key == UNCLASSIFIED[0] else label_of(DOMAINS, key)
    parts = [p.strip() for p in re.split(r';| / ', text or '') if p.strip() and p.strip().lower() != category.lower()]
    return ('<span class="obs-pills">' + (f'<span class="obs-pill obs-pill-cat">{esc(category)}</span>' if category else '')
            + ''.join(f'<span class="obs-pill">{esc(p)}</span>' for p in parts) + '</span>')


# The distributed representation of a record, as in tab:domain of the paper.
# tab:domain of the paper: what each record distributes (its "artifact"); the keys are the colours of the bar
ARTIFACTS = [('pktder', 'Tr. + Der.', 'network traces together with derived records'),
             ('pkt', 'Tr.', 'network traces only (for automotive and V2X: raw CAN/Ethernet frames or V2X messages)'),
             ('der', 'Der.', 'derived records only: flows, logs or feature tables')]
# the other columns of tab:domain
EXTRA = [('real', 'Real', 'recorded in a real network, installation or vehicle'),
         ('deriv', 'Derived', 'derivative of an earlier capture'),
         ('recent', '2023+', 'first released in 2023 or later')]


def representation_of(rec):
    """The artifact column of a record, None when it distributes neither traces nor derived records."""
    a = rec.get('artifact')
    if not a or not (a.get('traces') or a.get('derived')):
        return None
    return 'pktder' if a['traces'] and a['derived'] else 'pkt' if a['traces'] else 'der'


def year_span(rec):
    """The first and last year of a record ("2011–17" -> 2011, 2017; "2019" -> 2019, 2019), or None."""
    m = re.match(r'(\d{4})(?:\s*[–-]\s*(\d{2,4}))?', str(rec.get('year') or ''))
    if not m:
        return None
    start = int(m.group(1))
    end = m.group(2)
    end = int(end) if end and len(end) == 4 else int(str(start)[:2] + end) if end else start
    return start, max(start, end)


def year_group(records):
    """The Year filter: from a year to a year (the same year twice, or only one of them, for a single year)."""
    spans = [year_span(r) for r in records if year_span(r)]
    first, last = min(s for s, _ in spans), max(e for _, e in spans)
    options = ''.join(f'<option value="{y}">{y}</option>' for y in range(last, first - 1, -1))
    return f'''            <details class="obs-facet-group" open>
              <summary>Year<span class="obs-facet-active" data-active-count="year" hidden></span></summary>
              <div class="obs-year">
                <label>From<select id="obs-year-from"><option value="">Any</option>{options}</select></label>
                <label>To<select id="obs-year-to"><option value="">Any</option>{options}</select></label>
                <p class="obs-year-note">For a single year, choose it in both. A dataset spanning several years matches if any of them is in the range.</p>
              </div>
            </details>'''


def first_year(rec):
    m = re.match(r'\d{4}', str(rec.get('year') or ''))
    return int(m.group(0)) if m else None


def domain_table(records):
    """tab:domain of the paper: the rows of each per-domain table by distributed artifact (a stacked bar with
    the counts), then the records acquired in real networks, the derivatives and the releases since 2023
    (the captures listed inside a family row, "table_row": false, are not rows)."""
    keys = [k for k, _, _ in ARTIFACTS] + [k for k, _, _ in EXTRA]
    rows = {}
    for r in records:
        if not r.get('category') or not r.get('table_row', True):
            continue
        c = rows.setdefault(r['category'], dict.fromkeys(['n', 'avail'] + keys, 0))
        c['n'] += 1
        c['avail'] += r.get('access') != 'unavailable'
        kind = representation_of(r)
        if kind:
            c[kind] += 1
        c['real'] += r.get('acquisition') == 'real'
        c['deriv'] += bool(r.get('parents') or r.get('derived') is True or r.get('derived_from'))
        c['recent'] += (first_year(r) or 0) >= 2023
    order = sorted(rows, key=lambda k: (-rows[k]['n'], label_of(DOMAINS, k)))
    top = max(sum(v[k] for k, _, _ in ARTIFACTS) for v in rows.values())
    total = {k: sum(rows[d][k] for d in rows) for k in ['n', 'avail'] + keys}
    uncounted = total['n'] - sum(total[k] for k, _, _ in ARTIFACTS)

    def line(name, counts, cls='', key=None):
        shown = sum(counts[k] for k, _, _ in ARTIFACTS)
        segs = ''.join(f'<span class="obs-rep-{k}" style="flex-grow:{counts[k]}" title="{esc(label)}: {counts[k]}"></span>'
                       for k, label, _ in ARTIFACTS if counts[k])
        bar = f'<span class="obs-rep-bar" style="width:{100 * shown / top:.1f}%">{segs}</span>' if key else ''
        # on a phone the count columns are hidden: the counts go under the bar
        bar += ('<span class="obs-rep-mini">' + ''.join(
            f'<span><span class="obs-rep-key obs-rep-{k}" aria-hidden="true"></span>'
            f'<span class="visually-hidden">{esc(label)}: </span>{counts[k]}</span>'
            for k, label, _ in ARTIFACTS if counts[k])
            + '<span class="obs-rep-mini-extra">' + f'Available {counts["avail"]} · ' + ' · '.join(f'{esc(label)} {counts[k]}' for k, label, _ in EXTRA) + '</span></span>')
        head = (f'<a href="?domain={key}#catalogue"><span class="obs-dot" data-domain="{key}" aria-hidden="true"></span>{esc(name)}</a>'
                if key else esc(name))
        cells = ''.join(f'<td class="obs-rep-n{" obs-rep-gap" if k == EXTRA[0][0] else ""}{" is-zero" if not counts[k] else ""}">{counts[k]}</td>'
                        for k in keys)
        return f'              <tr{cls}><th scope="row">{head}</th><td class="obs-rep-total">{counts["n"]}</td><td class="obs-rep-avail{" is-short" if counts["avail"] < counts["n"] else ""}">{counts["avail"]}</td><td class="obs-rep-cell">{bar}</td>{cells}</tr>'

    legend = ''.join(f'<li><span class="obs-rep-key obs-rep-{k}" aria-hidden="true"></span><strong>{esc(label)}</strong> {esc(text)}</li>'
                     for k, label, text in ARTIFACTS)
    legend += '<li><strong>Available</strong> can be obtained today: not withdrawn by its source and already released</li>'
    legend += ''.join(f'<li><strong>{esc(label)}</strong> {esc(text)}</li>' for _, label, text in EXTRA)
    note = (f'<p class="obs-rep-note">{uncounted} record{"s" if uncounted != 1 else ""} distribute{"" if uncounted != 1 else "s"} '
            'neither network traces nor derived records (only raw HTTP requests) and '
            f'{"are" if uncounted != 1 else "is"} not counted in the artifact columns.</p>') if uncounted else ''
    heads = ''.join(f'<th scope="col" class="obs-rep-n"><span class="obs-rep-key obs-rep-{k}" aria-hidden="true"></span>{esc(label)}</th>'
                    for k, label, _ in ARTIFACTS)
    heads += ''.join(f'<th scope="col" class="obs-rep-n{" obs-rep-gap" if k == EXTRA[0][0] else ""}">{esc(label)}</th>' for k, label, _ in EXTRA)
    body = '\n'.join(line(label_of(DOMAINS, k), rows[k], key=k) for k in order)
    return f'''        <details class="obs-model obs-rep">
          <summary>
            <span class="obs-m-sum"><span class="obs-model-title">Eligible records by application domain</span>
              <span class="obs-m-lead">One row per domain table of the paper: what its records distribute, how many are available, real, derived and recent.</span></span>
            <span class="obs-m-chev" aria-hidden="true"></span>
          </summary>
          <div class="obs-m-body">
            <p class="obs-m-intro">Each per-domain table of the paper is one row: what its records distribute, how many were recorded in real networks or installations, how many derive from earlier captures and how many were released since 2023. Select a domain to see its datasets.</p>
            <div class="obs-rep-scroll">
              <table class="obs-rep-table">
                <thead><tr><th scope="col">Domain</th><th scope="col" class="obs-rep-total">Number</th><th scope="col" class="obs-rep-avail" title="Not withdrawn by their source and already released">Available</th><th scope="col" class="obs-rep-cell"><span class="visually-hidden">Distributed artifacts</span></th>{heads}</tr></thead>
                <tbody>
{body}
                </tbody>
                <tfoot>
{line('Total', total, ' class="obs-rep-sum"')}
                </tfoot>
              </table>
            </div>
            <ul class="obs-rep-legend">{legend}</ul>
            {note}
          </div>
        </details>'''


def entity_model(data):
    """The entity model of the paper, closed by default: the dataset at the centre, five entities above it
    (where it comes from, dashed when optional) and five below (what it contains and how to get it);
    each value is a pill that opens the catalogue with its filter."""
    def value(i):
        if not i.get('filter'):
            return f'<span class="obs-m-val">{esc(i["label"])}</span>'
        dot = f'<span class="obs-dot" data-domain="{i["domain"]}" aria-hidden="true"></span>' if i.get('domain') else ''
        return f'<a class="obs-m-val" href="?{esc(i["filter"].replace(":", "="))}#catalogue">{dot}{esc(i["label"])}</a>'

    def card(e):
        items = e['items']
        if items == 'domains':
            items = [{'label': label, 'filter': f'domain:{k}', 'domain': k} for k, label, _ in DOMAINS]
        values = ''.join(f'<li>{value(i)}</li>' for i in items)
        optional = e.get('optional')
        return (f'              <div class="obs-m-card{" is-optional" if optional else ""}">\n'
                f'                <h4>{esc(e["name"])}{"<span class=\"obs-m-opt\">optional</span>" if optional else ""}</h4>\n'
                f'                <p>{esc(e["text"])}</p>{f"<ul>{values}</ul>" if values else ""}\n'
                f'              </div>')

    m = data['model']
    top = '\n'.join(card(e) for e in m['top'])
    bottom = '\n'.join(card(e) for e in m['bottom'])
    return f'''        <details class="obs-model">
          <summary>
            <span class="obs-m-sum"><span class="obs-model-title">Entity model</span>
              <span class="obs-m-lead">How every dataset is described: the dataset and the ten entities linked to it, as in the paper.</span></span>
            <span class="obs-m-chev" aria-hidden="true"></span>
          </summary>
          <div class="obs-m-body">
            <p class="obs-m-intro">{esc(data['model_intro'])}</p>
            <p class="obs-m-band">Where it comes from</p>
            <div class="obs-m-row obs-m-top">
{top}
            </div>
            <div class="obs-m-core"><span>Dataset</span></div>
            <div class="obs-m-row obs-m-bottom">
{bottom}
            </div>
            <p class="obs-m-band">What it contains and how to get it</p>
          </div>
        </details>'''


def rating_button(rec):
    """The rating of a record, right of its name in the card: the average stars and the number of ratings, or empty
    stars and "Rate" when nobody has rated it yet; either way it opens the reviews in the dialog."""
    if not RATINGS:
        return ''
    rated = rec.get('_rating')
    if rated:
        text = f'{rated["avg"]:.1f} out of 5 from {rated["count"]} rating{"s" if rated["count"] != 1 else ""}'
        inner = f'{stars(rated["avg"], text)}<span class="obs-rating-avg">{rated["avg"]:.1f}</span><span class="obs-rating-n">({rated["count"]})</span>'
    else:
        text = 'Not yet rated: rate this dataset'
        inner = f'{stars(0, "Not yet rated")}<span class="obs-rating-n">Rate</span>'
    return (f'<button type="button" class="obs-rating{"" if rated else " is-empty"}" data-open="{esc(rec["id"])}" '
            f'data-reviews="{"reviews" if rated else "rate"}" title="{esc(text)}">{inner}</button>')


def item(rec):
    """One record: a card, or a row of the table view (the same markup, laid out by css)."""
    attrs = {
        'data-id': rec['id'], 'data-family': rec['_family'],
        'data-head': 'true' if rec['_head'] else 'false', 'data-domain': rec['_domain'],
        'data-facets': rec['_facets'],
        'data-years': ' '.join(map(str, year_span(rec) or ())),
        'data-search': ' '.join([rec['name'], ' '.join(rec.get('aliases') or []), rec.get('task', ''), rec.get('domain', ''), ' '.join(rec.get('data') or []),
                                 rec.get('family') or '', rec.get('derived_from') or '', label_of(DOMAINS, rec['_domain']),
                                 'traffic group mirage' if rec['_ours'] else '',
                                 label_of(TASKS, rec['_task']),
                                 # the free text of the card and of its dialog: description, paper (authors, title) and tools
                                 rec.get('notes') or '', (rec.get('paper') or {}).get('cite', ''), (rec.get('paper') or {}).get('title', ''),
                                 rec.get('derivation_tool') or ''] + [label_of(FORMATS, f) for f in rec['_formats']]
                                + [label for k, label, _ in ATTACKS + PROTOCOLS if f'attack:{k}' in rec['_facets'].split()
                                   or f'protocol:{k}' in rec['_facets'].split()]).lower(),
    }
    family = ''
    captures = rec['_captures']
    others = rec['_size'] - 1 - len(captures)
    if captures:
        attrs['data-search'] += ' ' + ' '.join(c['name'] for c in captures).lower()
        family = (f'<button type="button" class="obs-family" data-open="{esc(rec["id"])}">'
                  f'{len(captures)} capture{"s" if len(captures) > 1 else ""} inside</button>')
    if others > 0 and rec['_head']:
        family += (f'<button type="button" class="obs-family" data-expand="{esc(rec["_family"])}" aria-expanded="false">'
                   f'+ {others} more in this family</button>')
    elif rec['_size'] > 1 and not rec['_head']:
        family = f'<span class="obs-sub">Family: {esc(rec["_family"])}</span>'
    if rec.get('derived_from'):
        family += f'<span class="obs-sub">Derived from {esc(rec["derived_from"])}</span>'
    if rec.get('year'):
        family = f'<span class="obs-sub obs-year">{esc(rec["year"])}</span>' + family
    if rec['_children']:
        n = len(rec['_children'])
        family += f'<span class="obs-sub">{n} derived dataset{"s" if n > 1 else ""}</span>'
    marks = ''
    if new_until(rec):   # shown by the script until that day, so that it expires without a rebuild
        # a golden ribbon across the top right corner of the card (and a tag in the table view)
        marks += (f'<span class="obs-fold" data-new-until="{new_until(rec)}" hidden><span class="obs-fold-label">New</span></span>'
                  f'<span class="tag tag-new obs-new" data-new-until="{new_until(rec)}" hidden>New</span>')
    if rec['_ours']:
        marks += '<span class="tag tag-accent">Traffic group</span>'
    if rec.get('access') in ('registration', 'request', 'restricted'):
        marks += f'<span class="tag">{ACCESS[rec["access"]]}</span>'
    elif rec.get('access') == 'unavailable':
        status = STATUS.get(rec.get('status'))
        marks += (f'<span class="tag" title="Not available: {esc(status[1])}">{esc(status[0])}</span>' if status else
                  '<span class="tag" title="Withdrawn or not yet released">Not available</span>')
    if rec['_mixed']:
        marks += '<span class="tag" title="Part of the data is not network traffic: the traffic component must be verified">Mixed modality</span>'
    new_tab = '<span class="visually-hidden"> (opens in a new tab)</span>'
    links = []
    if rec.get('url'):
        links.append(f'<a href="{esc(rec["url"])}">Dataset page</a>' if rec['_ours'] else
                     f'<a href="{esc(rec["url"])}" target="_blank" rel="noopener"'
                     + (f' title="Listed in the {esc(rec["_index"])}">Dataset index' if rec['_index'] else '>Download page') + f'{new_tab}</a>')
    paper = rec.get('paper') or {}
    paper_url = f'https://doi.org/{paper["doi"]}' if paper.get('doi') else paper.get('url')
    if paper_url:
        links.append(f'<a href="{esc(paper_url)}" target="_blank" rel="noopener" class="obs-paper" title="{esc(paper.get("cite", ""))}">Paper{new_tab}</a>')
    links.append(f'<button type="button" class="obs-report" data-correct="{esc(rec["id"])}">Report a correction</button>')
    source = ''.join(links)
    data = rec.get('data') or []
    chips = ''.join(f'<li>{esc(d)}</li>' for d in data[:4]) + (f'<li class="obs-more">+{len(data) - 4}</li>' if len(data) > 4 else '')
    attr = ' '.join(f'{k}="{esc(v)}"' for k, v in attrs.items())
    capture = ' is-capture' if not rec.get('table_row', True) else ''   # a capture inside a family row of a table
    return f'''              <article class="obs-item{capture}" {attr}>
                <p class="obs-c-domain"><span class="obs-dot" data-domain="{rec['_domain']}" aria-hidden="true"></span>{domain_pills(rec['_domain'], rec.get('domain'))}</p>
                <div class="obs-c-name"><div class="obs-c-title"><h3><button type="button" class="obs-name" data-open="{esc(rec['id'])}">{esc(rec['name'])}</button></h3>{rating_button(rec)}</div>{family}{f'<span class="obs-marks">{marks}</span>' if marks else ''}</div>
                <p class="obs-c-task">{esc(rec.get('task') or '—')}</p>
                <ul class="obs-c-data" aria-label="Traffic data">{chips or '<li>—</li>'}</ul>
                <p class="obs-c-src">{source}</p>
                {f'<p class="obs-c-checked">Last checked <time datetime="{CHECKED[rec["id"]]}">{day_text(CHECKED[rec["id"]])}</time></p>' if rec['id'] in CHECKED else ''}
              </article>'''


# The optional characteristics of the submit form: the columns of the paper tables (entity model).
SUBMIT_FAMILIES = ['Brute force', 'Botnet / C2', '(D)DoS', 'Exfiltration', 'Infiltration / lateral movement',
                   'Malware / backdoor / worm', 'Reconnaissance / scan', 'Exploitation', 'Web attacks',
                   'Spoofing / MitM / injection', 'Fuzzing', 'Replay', 'Jamming', 'MITRE ATT&CK tactics', 'Other']


def characteristics_fieldset():
    def boxes(name, values, kind='checkbox'):
        return '\n'.join(f'              <label class="obs-check"><input type="{kind}" name="{name}" value="{esc(v)}"> {esc(v)}</label>'
                         for v in values)
    return f'''          <fieldset class="obs-optional obs-proposal">
            <legend>Dataset characteristics <span class="obs-opt-tag">optional</span></legend>
            <p class="obs-form-note">These are the details the Observatory shows for every dataset. None of them is required,
            but each one you fill in saves us a lookup and gets your dataset listed sooner and more accurately: thank you!</p>
            <div class="gate-grid">
              <label>Year of release<input name="year" inputmode="numeric" placeholder="e.g. 2024"></label>
              <label>Size<input name="size" placeholder="e.g. 12 GB, 3.4M flows"></label>
              <label class="gate-wide">Tool used for derived records<input name="derivation_tool" placeholder="e.g. CICFlowMeter, Zeek, Argus, nfdump, custom"></label>
            </div>
            <p class="obs-form-label">Artifacts distributed</p>
            <div class="obs-checks">
{boxes('artifact', ['Network traces (PCAP, CAN or V2X logs)', 'Derived information (flows, features, logs)'])}
            </div>
            <p class="obs-form-label">Capture scenario</p>
            <div class="obs-checks">
{boxes('acquisition', ['Real devices and networks', 'Simulated / emulated', 'Hybrid testbed', 'Merge of existing datasets'], 'radio')}
            </div>
            <p class="obs-form-label">Labels</p>
            <div class="obs-checks">
{boxes('labeling', ['Binary', 'Multi-class', 'Multi-label', 'Weak / heuristic', 'Unlabelled'])}
            </div>
            <div class="gate-grid">
              <label>Benign traffic included<select name="benign"><option value="">Choose…</option><option>Yes</option><option>No</option></select></label>
              <label>Number of attack classes<input name="attack_classes" inputmode="numeric" placeholder="e.g. 7"></label>
            </div>
            <p class="obs-form-label">Attack families covered</p>
            <div class="obs-checks">
{boxes('attack_families', SUBMIT_FAMILIES)}
            </div>
            <p class="obs-form-label">Lineage</p>
            <div class="obs-checks">
{boxes('lineage', ['Original acquisition', 'Derived from other datasets'], 'radio')}
            </div>
            <div class="gate-grid">
              <label class="gate-wide">Derived from <small>(if derived: which datasets)</small><input name="parents" placeholder="e.g. CIC-IDS2017, UNSW-NB15"></label>
              <label>Part of a family or series<input name="family" placeholder="e.g. CIC IoT datasets"></label>
              <label>Licence<input name="licence" placeholder="e.g. CC BY 4.0"></label>
            </div>
          </fieldset>'''


BELL = ('<svg class="obs-bell" viewBox="0 0 24 24" aria-hidden="true"><path d="M6 16.5V11a6 6 0 0 1 12 0v5.5l1.6 1.9a.6.6 0 0 1-.46 1H4.86a.6.6 0 0 1-.46-1L6 16.5Z"/>'
        '<path d="M9.8 20.5a2.3 2.3 0 0 0 4.4 0"/><path class="obs-bell-ring" d="M19.5 4.5c1.3 1.1 2.1 2.6 2.3 4.3M4.5 4.5C3.2 5.6 2.4 7.1 2.2 8.8"/></svg>')


def updates_section(data):
    """The bell: a short invitation and a dialog to receive an email when datasets of the chosen domains are added."""
    boxes = '\n'.join(f'                <label class="obs-check obs-sub-cat"><input type="checkbox" name="categories" value="{k}">'
                      f'<span class="obs-dot" data-domain="{k}" aria-hidden="true"></span> {esc(label)}</label>'
                      for k, label, _ in DOMAINS)
    return f'''    <section class="section obs-updates" id="updates">
      <div class="container">
        <div class="obs-updates-card">
          <span class="obs-bell-badge">{BELL}</span>
          <div class="obs-updates-text">
            <h2 class="obs-updates-title">Stay updated on new datasets in your field</h2>
            <p>Choose the domains you work on, one, several or all of them: the Observatory will email you when a new dataset of interest to you is added.</p>
          </div>
          <button type="button" class="btn btn-primary obs-updates-open" data-subscribe>{BELL} Get updates</button>
        </div>
      </div>
    </section>

    <dialog class="gate obs-subscribe" id="obs-subscribe" aria-labelledby="obs-subscribe-title">
      <form class="gate-form" id="obs-subscribe-form" data-endpoint="{esc(data.get('submit_endpoint') or '')}" data-contact="{esc(data.get('contact') or '')}" data-cc="{esc(','.join(data.get('cc') or []))}" novalidate>
        <button type="button" class="gate-close" data-subscribe-close aria-label="Close">×</button>
        <p class="card-kicker">Observatory updates</p>
        <h2 id="obs-subscribe-title" class="gate-title">{BELL} Stay updated</h2>
        <p class="gate-lead">You will receive an email when new datasets are added to the domains you choose, and only then. You can unsubscribe at any time from the link in every email. If the first email does not arrive, look in your spam folder.</p>
        <fieldset>
          <legend class="obs-form-label">Domains of interest *</legend>
          <label class="obs-check obs-sub-all"><input type="checkbox" data-all> <strong>All domains</strong></label>
          <div class="obs-sub-cats">
{boxes}
          </div>
        </fieldset>
        <div class="gate-grid">
          <label>First name *<input name="first_name" autocomplete="given-name" required></label>
          <label>Last name *<input name="last_name" autocomplete="family-name" required></label>
          <label>Affiliation *<input name="organization" autocomplete="organization" required placeholder="University, company, institution"></label>
          <label>Role<select name="role"><option value="">Choose…</option><option>Professor</option><option>Researcher</option><option>PhD student</option><option>Student</option><option>Industry</option><option>Other</option></select></label>
          <label class="gate-wide">Email *<input name="email" type="email" autocomplete="email" required></label>
        </div>
        <label class="gate-check"><input type="checkbox" name="consent" required>
          <span>I agree that the Traffic research group stores these details only to send me the Observatory updates I asked for.</span></label>
        <p class="gate-error" role="alert" hidden></p>
        <p class="obs-done" role="status" hidden></p>
        <div class="gate-actions"><button type="submit" class="btn btn-primary">Subscribe</button></div>
      </form>
    </dialog>'''


def updates_feed(records):
    """observatory/updates.json: the datasets to announce by email ("notify": true, ticked in the editor's
    Observatory tab); the Apps Script sends each of them once to the subscribers of its domain."""
    return {'domains': {k: label for k, label, _ in DOMAINS},
            'datasets': [{'id': r['id'], 'name': r['name'], 'domain': r['_domain'], 'year': r.get('year') or '',
                          'task': r.get('task') or '', 'url': r.get('url') or '',
                          'paper': ' — '.join(x for x in ((r.get('paper') or {}).get('cite'), (r.get('paper') or {}).get('title')) if x)}
                         for r in records if r.get('notify')]}


# The 14 domains of the paper (Tab. 2), as named in the Domain filter: the menu of the submit form
PAPER_DOMAINS = [(k, label) for k, label, _ in DOMAINS if k not in ('mobile', 'benign')]
# The fields of a record that a correction can be about
CORRECTION_FIELDS = ['Domain', 'Year', 'Access', 'Acquisition', 'Labeling', 'Classes', 'Attack families',
                     'Traffic data / artifacts', 'Download link', 'Paper', 'Lineage', 'Other']


def submit_form(data):
    domain_options = '\n'.join(f'              <option>{esc(label)}</option>' for _, label in PAPER_DOMAINS)
    field_options = '\n'.join(f'                <option>{esc(f)}</option>' for f in CORRECTION_FIELDS)
    data_boxes = '\n'.join(f'              <label class="obs-check"><input type="checkbox" name="data" value="{esc(label)}"> {esc(label)}</label>'
                           for _, label, _ in FORMATS)
    return f'''    <section class="section" id="submit">
      <div class="container obs-submit">
        <div class="obs-submit-intro">
          <div class="section-head"><h2 class="section-title" data-title-correction="Report a correction">Submit your dataset</h2></div>
          <div class="obs-proposal-intro">
          <p>If you have collected and released a network-traffic dataset for cybersecurity research, propose it for the Observatory:
          it will be listed with its paper and distribution source.</p>
          <p>You can also point us to a dataset by others that is not in the catalogue, or report that the information about a listed
          dataset has changed. Every submission is reviewed against the eligibility criterion before it is added.</p>
          <p class="obs-criterion">{esc(data['eligibility'])}</p>
          </div>
          <div class="obs-correction-intro" hidden>
            <p>Report an error or a change in the record of a dataset: the field to correct, the value it should have and the source
            that shows it (the official page of the dataset, its paper or DOI).</p>
            <p>Corrections are checked by the maintainers against the source before being applied; every applied correction is listed in
            the <a href="changelog.html">changelog</a> with its date.</p>
          </div>
        </div>
        <form class="obs-form" id="obs-form" data-endpoint="{esc(data.get('submit_endpoint') or '')}" data-contact="{esc(data.get('contact') or '')}" data-cc="{esc(','.join(data.get('cc') or []))}" novalidate>
          <fieldset class="obs-correction" hidden disabled>
            <legend>Correction to a record</legend>
            <div class="gate-grid">
              <label class="gate-wide">Dataset<input name="record" readonly></label>
              <label>Record id<input name="record_id" readonly></label>
              <label>Field to correct *<select name="field" required><option value="">Choose…</option>
{field_options}
              </select></label>
              <label class="gate-wide">Proposed value *<textarea name="proposed" rows="3" required placeholder="The value the field should have"></textarea></label>
              <label class="gate-wide"><span>Evidence * <small>(link to the source: official page, paper or DOI)</small></span><input name="evidence" type="url" required placeholder="https://"></label>
              <label class="gate-check gate-wide"><input type="checkbox" name="maintainer" value="yes"> <span>I am an author / maintainer of this dataset</span></label>
              <label class="gate-wide"><span>Email <small>(optional, to be contacted about this correction)</small></span><input name="email" type="email" autocomplete="email"></label>
            </div>
            <p class="obs-correction-note">Corrections are checked by the maintainers against the source before being applied; every applied correction is listed in the changelog with its date.</p>
            <p><button type="button" class="obs-link" data-correction-cancel>Propose a new dataset instead</button></p>
          </fieldset>
          <fieldset class="obs-proposal">
            <legend>The dataset</legend>
            <div class="gate-grid">
              <label class="gate-wide">Dataset name *<input name="dataset" required placeholder="e.g. CICIoT2023"></label>
              <label class="gate-wide">Landing page or download URL *<input name="url" type="url" required placeholder="https://"></label>
              <label class="gate-wide"><span>Paper describing it <small>(DOI or link, optional)</small></span><input name="paper"></label>
              <label>Domain<select name="domain"><option value="">Choose…</option>
{domain_options}
              </select></label>
              <label>Access<select name="access"><option value="">Choose…</option><option>Open download</option><option>Registration</option><option>On request</option><option>Not yet public</option></select></label>
              <label class="gate-wide">Security task<input name="task" placeholder="e.g. intrusion detection, C2 detection, misbehavior detection"></label>
            </div>
            <p class="obs-form-label">Traffic data distributed</p>
            <div class="obs-checks">
{data_boxes}
            </div>
            <label class="obs-wide-label">Short description *<textarea name="description" rows="4" required placeholder="What the dataset contains, how and where it was captured, what it is for…"></textarea></label>
          </fieldset>
{characteristics_fieldset()}
          <fieldset class="obs-proposal">
            <legend>About you</legend>
            <div class="gate-grid">
              <label>Name *<input name="name" autocomplete="name" required></label>
              <label>Organization *<input name="organization" autocomplete="organization" required></label>
              <label>Email *<input name="email" type="email" autocomplete="email" required></label>
              <label>Role<select name="role"><option>Author of the dataset</option><option>User of the dataset</option><option>Other</option></select></label>
            </div>
          </fieldset>
          <label class="gate-check"><input type="checkbox" name="consent" required>
            <span>I agree that these details are stored by the Traffic research group only to review this submission and, if needed, to contact me about it.</span></label>
          <p class="gate-error" role="alert" hidden></p>
          <p class="obs-done" role="status" hidden></p>
          <div class="gate-actions"><button type="submit" class="btn btn-primary" data-label-correction="Send the correction">Submit the dataset</button></div>
        </form>
      </div>
    </section>'''


def page_data(records, history=None):
    """The record details shown in the dialog (the table carries only what the filters need)."""
    keep = ('id', 'name', 'url', 'task', 'domain', 'year', 'data', 'representation', 'access', 'evidence', 'family', 'derived_from',
            'paper', 'notes', 'acquisition', 'labeling', 'derivation_tool', 'parents', 'parents_text', 'new_since', 'status', 'aliases')
    table = ('artifact', 'classes', 'attack_families')   # kept also when empty: an empty list is "none", a missing one "not documented"
    out = []
    for r in records:
        item = {k: r[k] for k in keep if r.get(k)}
        item.update({k: r[k] for k in table if k in r})
        if r.get('size'):
            item['volume'] = r['size']
        if r['_children']:
            item['children'] = [c['id'] for c in r['_children']]
        if r['_captures']:
            item['captures'] = [c['id'] for c in r['_captures']]
        if new_until(r):
            item['new_until'] = new_until(r)
        if history and history.get(r['id']):
            item['history'] = history[r['id']]
        if r.get('_rating'):
            item['rating'] = r['_rating']
        if r['id'] in CHECKED:
            item['checked'] = CHECKED[r['id']]
        item.update(size=r['_size'], index=r['_index'], mixed=r['_mixed'], ours=r['_ours'],
                    domainGroup=label_of(DOMAINS, r['_domain']), domainKey=r['_domain'])
        out.append(item)
    meta = {k: history[k] for k in ('_since', '_first', '_current', '_title')} if history else {}
    payload = json.dumps({'records': out, 'log': meta, 'ratings': RATINGS}, ensure_ascii=False, separators=(',', ':'))
    return payload.replace('</', '<\\/')


def observatory_page(data, history=None):
    global RATINGS, IN_RELEASE
    RATINGS = bool(data.get('ratings', True))
    IN_RELEASE = release_ids(data)
    if RELEASES:
        RELEASE_STEPS[:] = ([(release_key(v), f'v{v}' if i == 0 else f'Added in v{v}') for i, (v, _) in enumerate(RELEASES)]
                            + [('after', f'Added after v{RELEASES[-1][0]}')])
    CHECKED.clear()
    CHECKED.update(last_checked(data, history))
    records = all_records(data)
    families = enrich(records)
    about = '\n'.join('          <p>' + re.sub(r'\*\*(.+?)\*\*', r'<strong>\1</strong>', esc(p)) + '</p>' for p in data['about'])
    model = entity_model(data)
    for r in records:
        r['_facets'] = facet_values(r)
    rows = '\n'.join(item(r) for r in records if r.get('table_row', True))
    hero = engine(data, records, families)

    main = f'''{hero}

    <section class="section section-alt obs-results" id="catalogue">
      <div class="container">
        <div class="obs-browse">
          <aside class="obs-facets" id="obs-facets" aria-label="Filters">
            <div class="obs-facets-head">
              <p class="obs-facets-title">Filters</p>
              <button type="button" class="pub-clear" id="obs-clear" hidden>Clear all</button>
              <button type="button" class="obs-facets-close" data-facets-close aria-label="Close the filters">×</button>
            </div>
{facet_panel([r for r in records if r.get('table_row', True)])}
            <div class="obs-facets-foot"><button type="button" class="btn btn-primary" data-facets-close>Show <span id="obs-facets-shown"></span> results</button></div>
          </aside>
          <div class="obs-main">
            <section class="obs-ai" id="obs-ai" aria-live="polite" aria-label="AI-assisted results" hidden></section>
            <div class="obs-bar">
              <button type="button" class="btn btn-ghost obs-facets-toggle" id="obs-facets-toggle" aria-controls="obs-facets" aria-expanded="false">Filters<span id="obs-facets-n"></span></button>
              <label class="obs-sort"><span>Sort by</span><select id="obs-sort"><option value="new" selected>New first</option><option value="catalogue">Catalogue order</option><option value="name">Name A–Z</option><option value="name-desc">Name Z–A</option><option value="year-desc">Year, newest first</option><option value="year">Year, oldest first</option><option value="size-desc">Size, largest first</option><option value="classes-desc">Attack classes, most first</option><option value="families-desc">Attack families, most first</option><option value="derived-desc">Derived datasets, most first</option><option value="family-desc">Family size, largest first</option><option value="domain">Domain</option><option value="access">Access, open first</option><option value="paper">Paper identified first</option>{'<option value="rating">Rating, highest first</option>' if RATINGS else ''}</select></label>
              <div class="obs-view" role="group" aria-label="Layout">
                <button type="button" data-view="cards" aria-pressed="true" title="Cards"><svg viewBox="0 0 16 16" aria-hidden="true"><rect x="1.5" y="1.5" width="5.5" height="5.5" rx="1"/><rect x="9" y="1.5" width="5.5" height="5.5" rx="1"/><rect x="1.5" y="9" width="5.5" height="5.5" rx="1"/><rect x="9" y="9" width="5.5" height="5.5" rx="1"/></svg><span class="visually-hidden">Cards</span></button>
                <button type="button" data-view="table" aria-pressed="false" title="Table"><svg viewBox="0 0 16 16" aria-hidden="true"><path d="M1.5 3h13M1.5 8h13M1.5 13h13"/></svg><span class="visually-hidden">Table</span></button>
              </div>
            </div>
            <div class="obs-active" id="obs-active" hidden></div>
            <div class="obs-list-wrap">
              <div class="obs-list-head" aria-hidden="true"><span>Dataset</span><span>Domain</span><span>Security task</span><span>Traffic data</span><span>Links</span></div>
              <div class="obs-list" id="obs-list">
{rows}
              </div>
              <p class="pub-empty" id="obs-empty" hidden>No dataset matches this search. Try fewer words or remove a filter.</p>
            </div>
            <p class="obs-note">Counts refer to the catalogue as of {updated(data).day} {updated(data):%B %Y}.</p>
          </div>
        </div>
      </div>
    </section>

{updates_section(data)}

    <section class="section page-body" id="about">
      <div class="container">
        <div class="section-head"><h2 class="section-title">About the Observatory</h2></div>
        <div class="prose obs-about">
{about}
          <p>Answers to common questions, such as which datasets include packet captures, which cover IoT, industrial, vehicular
          or 5G networks, and how to cite the Observatory, are collected in the <a href="faq.html">FAQ</a>.</p>
        </div>
{model}
{domain_table(records)}
      </div>
    </section>

{submit_form(data)}

    <dialog class="gate obs-dialog" id="obs-dialog" aria-labelledby="obs-dialog-title">
      <div class="gate-form">
        <button type="button" class="gate-close" data-dialog-close aria-label="Close">×</button>
        <div data-dialog-body></div>
      </div>
    </dialog>
    <script type="application/json" id="obs-data">{page_data(records, history)}</script>'''

    page = site.frame(f'{data["title"]} | Traffic',
                      'Curated catalogue of network-traffic datasets for AI-based cybersecurity, linked to their papers and distribution sources.',
                      main, 'observatory')
    if data.get('noindex', is_hidden(data)):
        page = page.replace('<meta name="viewport"', '<meta name="robots" content="noindex, nofollow">\n  <meta name="viewport"', 1)
    # frame() adds the Datasets script; this page has its own.
    page = re.sub(r'\n  <script src="\.\./js/datasets\.js(?:\?v=[0-9a-f]*)?" defer></script>',
                  '\n  <script src="../js/observatory.js" defer></script>', page, count=1)
    page = seo_head(page, data, OBS_URL, data['title'], data.get('description') or data['lead'], structured_data(data, records))
    return with_feedback(page, data)


def build():
    data = load()
    with open(site.DATA, encoding='utf-8') as f:   # the notes of the Datasets menu
        ds = json.load(f)
    site.MENU_NOTES.update(mirage=site.page(ds, 'menu_mirage'), genai=site.page(ds, 'menu_genai'))
    os.makedirs(OUT, exist_ok=True)
    cached_path = os.path.join(OUT, 'changelog.json')   # the entries, for builds without the git history
    try:
        with open(cached_path, encoding='utf-8') as f:
            cached = json.load(f)
    except (OSError, ValueError):
        cached = {}
    log = observatory_changelog.changelog(data, ROOT, cached, {k: label for k, label, _ in DOMAINS})
    observatory_changelog.freeze(data, ROOT, os.path.join(OUT, 'releases'))
    global LAST_CHANGE
    LAST_CHANGE = max((e['date'] for e in log['entries']), default='')
    history = dict(log['history'], _since=log['since'], _first=log['first'], _current=log['current'], _title=data['title'])
    with open(os.path.join(OUT, 'index.html'), 'w', encoding='utf-8') as f:
        f.write(observatory_page(data, history))
    records = all_records(data)
    enrich(records)
    with open(os.path.join(OUT, 'catalogue.json'), 'w', encoding='utf-8') as f:
        json.dump(ai_catalogue(data, records), f, ensure_ascii=False, indent=1)
        f.write('\n')
    with open(os.path.join(OUT, 'updates.json'), 'w', encoding='utf-8') as f:   # read by the Apps Script (email updates)
        json.dump(updates_feed(records), f, ensure_ascii=False, indent=1)
        f.write('\n')
    with open(cached_path, 'w', encoding='utf-8') as f:
        json.dump({'since': log['since'], 'entries': log['entries']}, f, ensure_ascii=False, indent=1)
        f.write('\n')
    with open(os.path.join(OUT, 'changelog.html'), 'w', encoding='utf-8') as f:
        f.write(changelog_page(data, log))
    with open(os.path.join(OUT, 'faq.html'), 'w', encoding='utf-8') as f:
        f.write(faq_page(data, records))
    return len(all_records(data)), update_features(data)


if __name__ == '__main__':
    count, bands = build()
    import stamp_assets
    stamp_assets.stamp()
    print(f'Observatory page rebuilt: {count} records in observatory/index.html, feature band in {bands} pages')
