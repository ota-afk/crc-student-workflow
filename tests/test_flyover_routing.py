"""Routing: the page lives in the address bar, so Back/Forward and the logo work."""

from test_flyover_app import app_with


def back_to(app, page):
    """What the browser does on Back/Forward: the address changes, then the app reruns."""
    if page is None:
        app.query_params.pop('page', None)
    else:
        app.query_params['page'] = page
    return app.run()


def test_each_page_is_written_to_the_address(monkeypatch):
    app = app_with(monkeypatch)
    assert app.query_params.get('page') == 'workflow'
    app.button(key='flyover_checklist').click().run()
    assert app.query_params.get('page') == 'checklist'


def test_back_and_forward_move_between_pages(monkeypatch):
    app = app_with(monkeypatch)
    chosen = app.session_state['flyover_detail']
    app.button(key='flyover_checklist').click().run()
    back_to(app, 'workflow')
    assert not app.exception
    assert app.session_state['flyover_page'] == 'workflow'
    assert app.session_state['flyover_detail'] == chosen  # the chosen task is kept
    back_to(app, 'checklist')
    assert app.session_state['flyover_page'] == 'checklist'


def test_the_logo_goes_home_and_continue_goes_back_to_the_route(monkeypatch):
    app = app_with(monkeypatch)
    app.button(key='flyover_checklist').click().run()
    app.button(key='flyover_home').click().run()
    assert not app.exception
    assert app.session_state['flyover_page'] == 'welcome'
    assert 'page' not in app.query_params  # the welcome page is the bare address
    keys = {b.key for b in app.button}
    # Still aboard: no sign-in card, a way back instead; nothing was forgotten.
    assert 'flyover_welcome_continue' in keys and 'flyover_try_demo' not in keys
    assert 'flyover_data' in app.session_state
    app.button(key='flyover_welcome_continue').click().run()
    assert app.session_state['flyover_page'] == 'workflow'
    assert app.query_params.get('page') == 'workflow'


def test_back_to_the_bare_address_is_the_welcome_page(monkeypatch):
    app = app_with(monkeypatch)
    back_to(app, None)
    assert app.session_state['flyover_page'] == 'welcome'
    assert 'flyover_welcome_continue' in {b.key for b in app.button}


def test_an_unknown_page_in_the_address_lands_on_the_route(monkeypatch):
    app = app_with(monkeypatch)
    back_to(app, 'nowhere')
    assert not app.exception
    assert app.session_state['flyover_page'] == 'workflow'
    assert app.query_params.get('page') == 'workflow'


def test_a_page_changed_in_the_app_wins_over_an_old_address(monkeypatch):
    # The session's own navigation (no browser change) is followed, then written out.
    app = app_with(monkeypatch)
    app.session_state['flyover_page'] = 'profile'
    app.run()
    assert app.session_state['flyover_page'] == 'profile'
    assert app.query_params.get('page') == 'profile'


def test_a_steps_source_chip_sits_beside_its_checkbox_not_in_the_label(monkeypatch):
    # A link inside a checkbox label only ticks the box, so the chip must be its own element
    # (an <a target="_blank">) to open the source in a new tab.
    from test_streamlit import base_payload
    data = base_payload()
    task = next(t for t in data['workflow'] if t['id'] == 'task_school_checkin')
    task['sources'] = [{'rule_id': 'rule_checkin', 'url': 'https://www.dmv.ca.gov/portal/',
                        'last_verified': None, 'verification_status': 'needs_verification'}]
    task['steps'] = [{'id': 'book', 'kind': 'book', 'text': 'Book a DMV visit',
                      'rule_id': 'rule_checkin', 'verification_status': 'needs_verification'}]
    app = app_with(monkeypatch, data)
    app.session_state['flyover_detail'] = 'task_school_checkin'
    app.session_state['flyover_page'] = 'checklist'
    app.run()
    assert not app.exception
    box = next(b for b in app.checkbox if b.key == 'flyover_step:task_school_checkin:book')
    assert box.label == 'Book a DMV visit'  # no link inside the label
    page = ' '.join(str(e.proto.body) for e in app.get('html'))
    assert ('<span class="fly-tick-src"> <a class="fly-source-tag" '
            'href="https://www.dmv.ca.gov/portal/" target="_blank"') in page
