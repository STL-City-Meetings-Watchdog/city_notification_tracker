"""Made-up pages shaped like the city's, for the bill and link tests."""


def index_page(*keys):
    rows = ''.join(
        f'<tr><td><a href="boardbill.cfm?bbDetail=true&BBId={k}">BB {n}</a><br>A title</td></tr>'
        for n, k in enumerate(keys, 1))
    return f'<h1>Board Bills In Session 2026-2027</h1><table class="data dataTable">{rows}</table>'.encode()


def committee_link(name):
    return f'<a href="/government/departments/aldermen/committees/committee.cfm?comId=1">{name}</a>'


def timeline_entry(n, on, step, committee=None):
    said = f'<p>Heard by the {committee_link(committee)}.</p>' if committee else '<p></p>'
    return (f'<li id="timeline-{n}"><div class="timeline-date">\n{on}\n</div><div class="timeline-info">'
            f'<h3 class="timeline-title"><span class="tooltip">{step}</span></h3>{said}</li>')


def bill_page(number='11', title='Speed Humps', status='Committee Hearing', timeline=()):
    entries = ''.join(timeline_entry(n, *e) for n, e in enumerate(timeline, 1))
    # The unclosed co-sponsor <p> is the city's.
    return f'''
<h1>Board Bill Number {number} In Session 2026-2027 </h1>
<p class="page-summary">
{title}
</p>
<div class="row"><div class="col-md-8"><h2>Summary</h2><p>Directs the installation
of speed humps.</p></div><div class="col-md-4"><h2>Download</h2><p>Latest Bill text:</p></div></div>
<h2>Overview</h2>
<div class="row">
<div class="col-md-6"><div class="content-block">
<p><strong>Session: </strong><a href="index.cfm?sessionbb=2026-2027">2026-2027</a></p>
<p><strong>Introduced: </strong>
05/01/2026</p>
<p><strong>Primary Sponsors:</strong>
President <a href="/government/departments/aldermen/representation/profile.cfm?id=1">Jane Doe
</a></p>
<p><strong>Latest Activity: </strong>
{status}
</p>
</div></div>
<div class="col-md-6"><div class="content-block">
<p><strong>Co-Sponsors: </strong></p>
<p><a href="/government/departments/aldermen/representation/profile.cfm?id=2">John Roe</a>
</div></div>
</div>
<h2>Legislative History</h2>
<ul class="list-group">{entries}</ul>
'''.encode()


def event_page(hears=(), engrosses=()):
    """``hears`` are BBIds; ``engrosses`` are printed numbers such as '109AAIC'."""
    items = ''.join(
        f'<p><strong>Discussion Item Number {n}</strong></p>'
        f'<p>The committee will engross Board Bill Number {number}.</p>'
        for n, number in enumerate(engrosses, 1))
    linked = ''.join(
        f'<p><strong><a href="/government/city-laws/board-bills/boardbill.cfm?bbDetail=true&BBId={k}">'
        f'Board Bill Number 1</a></strong></p><p>An ordinance.</p>' for k in hears)
    section = f'<h2 id="bills">Board Bills </h2>{linked}' if hears else ''
    return f'''
<h1>Budget Committee</h1>
<h2 id="overview">Overview</h2><p>Aldermanic Committee Meeting</p>
<h2 id="description">Description</h2><div>{items}</div>
{section}
<h2 id="resolutions">Resolutions</h2>
<p><a href="/government/city-laws/resolutions/resolution.cfm?id=9">Resolution 9</a></p>
<h2 id="contact">Contacts and Location</h2>
'''.encode()
