from datetime import datetime, timezone
from decimal import Decimal
from uuid import uuid4

import pytest

from opendirector.application.creation.creation_spend import quote_view, review_status
from opendirector.domain.creation.project import Project, ProjectSnapshot
from opendirector.domain.creation.spend import (
    OFFICIAL_URL, SpendCall, SpendObservation, SpendPolicy, SpendQuote, cap_adjustment, observed_call,
    price_line, spend_decision, video_units,
)

pytestmark = pytest.mark.cpu


def test_video_output_bound_uses_whole_milliseconds_only_for_measured_seconds():
    units = video_units({'num_frames': 124, 'fps': 24, 'duration': 5})
    assert units == {'requested_second': Decimal('5.166666666667'), 'output_second': Decimal('5.167')}
    assert video_units({'duration': 1.0001}) == {'requested_second': 1.0001, 'output_second': Decimal('1.001')}
    assert video_units({}, Decimal('2.00001'))['output_second'] == Decimal('2.001')
    assert video_units({'duration': -1}, 5) == video_units({}) == {}


def test_whole_millisecond_video_quotes_keep_their_approval_fingerprint():
    config = dict(id=uuid4(), modelId='video', price=dict(unit='output_second', rate='0.02', currency='USD'))
    for fields, seconds in [({'duration': 5}, 5), ({'num_frames': 123, 'fps': 24}, Decimal('5.125000000000'))]:
        old = price_line(config, 'video', {'output_second': seconds})
        new = price_line(config, 'video', video_units(fields))
        assert new.model_dump(mode='json') == old.model_dump(mode='json')


def test_connection_price_takes_precedence_and_an_alias_is_unpriced():
    config = dict(id=uuid4(), connectionType='api', url=OFFICIAL_URL, protocol='openai', modelId='glm-image')
    assert price_line(config, 'image', {}).amount == Decimal('0.10')
    mirror = dict(config, url='https://proxy.invalid/v1')
    assert price_line(mirror, 'image', {}).amount is None
    custom = dict(mirror, price=dict(unit='request', rate='0.40', currency='USD'))
    quote = SpendQuote(count=3, inputFingerprint='0' * 64, lines=[price_line(custom, 'image', {})])
    assert quote.total('USD') == Decimal('1.20')
    assert quote.total('CNY') is None
    assert price_line(dict(custom, connectionType='self_hosted'), 'image', {}).amount == Decimal('0.40')
    assert price_line(dict(mirror, connectionType='self_hosted'), 'image', {}).amount is None


def test_zero_provider_usage_is_preserved_without_changing_request_pricing():
    line = price_line(dict(id=uuid4(), modelId='speech', price=dict(unit='request', rate='.01', currency='USD')), 'speech', {})
    call = SpendCall(id=uuid4(), projectId=uuid4(), ownerId=uuid4(), line=line,
                     createdAt=datetime.now(timezone.utc), state='submitted')
    report = SpendObservation(callId=call.id, state='completed', evidence='provider', unit='input_character', usage=0)
    completed = observed_call(call, report)
    assert completed.providerUsage.quantity == 0 and completed.usage == 1
    assert completed.calculated == Decimal('.01')
    assert observed_call(completed, report) == completed
    assert observed_call(completed, SpendObservation(callId=call.id, state='completed')) == completed


def test_release_evidence_never_discards_recorded_usage_and_preserves_legacy_serialization():
    line = price_line(dict(id=uuid4(), modelId='image', price=dict(unit='request', rate='.40', currency='USD')), 'image', {})
    call = SpendCall(id=uuid4(), projectId=uuid4(), ownerId=uuid4(), line=line,
                     createdAt=datetime.now(timezone.utc), state='submitted')
    assert 'releaseReason' not in call.model_dump(mode='json')
    assert 'providerUsage' not in call.model_dump(mode='json')
    release = SpendObservation(callId=call.id, state='released', releaseReason='not_sent')
    released = observed_call(call, release)
    assert released.state == 'released' and released.releaseReason == 'not_sent'
    charge = SpendObservation(callId=call.id, state='completed', evidence='provider', reported='.35')
    completed = observed_call(released, charge)
    assert completed.state == 'completed' and completed.reported == Decimal('.35')
    assert completed.releaseReason is None
    assert observed_call(completed, release) == completed
    assert observed_call(call, SpendObservation(callId=call.id, state='released')) == call


@pytest.mark.parametrize('connection_type', ['api', 'self_hosted'])
def test_unverified_connection_has_no_price_and_explicit_zero_is_free(connection_type):
    config = dict(id=uuid4(), connectionType=connection_type, url='http://localhost:8000/v1',
                  protocol='openai', modelId='glm-image')
    unknown = price_line(config, 'image', {})
    assert unknown.source == 'unknown'
    assert unknown.price is None and unknown.amount is None
    explicit = price_line(dict(config, price=dict(unit='request', rate='0', currency='USD')), 'image', {})
    assert explicit.source == 'connection'
    assert explicit.price.rate == explicit.amount == 0
    assert explicit.sourceVersion is not None


@pytest.mark.parametrize('connection_type', ['api', 'self_hosted'])
def test_unknown_and_confirmed_free_follow_existing_budget_rules(connection_type):
    config = dict(id=uuid4(), connectionType=connection_type, url='http://localhost:8000/v1',
                  protocol='openai', modelId='image')
    unknown = SpendQuote(count=1, inputFingerprint='0' * 64, lines=[price_line(config, 'image', {})])
    free = SpendQuote(count=1, inputFingerprint='0' * 64,
        lines=[price_line(dict(config, price=dict(unit='request', rate='0', currency='USD')), 'image', {})])
    for policy, expected in [(SpendPolicy(), 'ready'), (SpendPolicy(threshold='1'), 'unknown_confirmation'),
                             (SpendPolicy(cap='1'), 'unpriced')]:
        summary = dict(policy=policy, unknown=0, available=Decimal(1))
        assert spend_decision(summary, unknown) == expected
        assert spend_decision(summary, free) == 'ready'


def test_fractional_recording_cost_preserves_a_valid_subcent_rate():
    config = dict(id=uuid4(), modelId='score', price=dict(unit='input_second', rate='0.000000000001', currency='USD'))
    assert price_line(config, 'score', {'input_second': Decimal('3.001')}).amount == Decimal('0.000000000003001')


def test_suggested_limit_rounds_up_only_if_the_policy_requires_it():
    assert cap_adjustment(Decimal('2.00'), Decimal('0.80'), Decimal('1.20')) == (Decimal('0.40'), Decimal('2.40'))
    assert cap_adjustment(Decimal(0), Decimal(0), Decimal('3.001e-12'))[1] == Decimal('4e-12')
    assert cap_adjustment(Decimal(0), Decimal('-10000'), Decimal('1e-24')) == (
        Decimal('10000.000000000000000000000001'), Decimal('10000.000000000001'))
    largest = SpendPolicy(cap='999999999999.999999999999').cap
    assert cap_adjustment(largest - Decimal('1e-12'), Decimal(0), Decimal('1e-24'))[1] == largest
    assert cap_adjustment(largest, Decimal(0), Decimal('1e-24'))[1] is None
    assert cap_adjustment(Decimal(0), Decimal(0), Decimal('1e28'))[1] is None


@pytest.mark.parametrize('state,field', [('completed', 'settled'), ('reserved', 'held')])
def test_preflight_and_review_retain_tiny_charges_in_the_existing_balance(state, field):
    project = Project(id=uuid4(), name='Budget', spendPolicy=SpendPolicy(cap='10000'))
    config = dict(id=uuid4(), modelId='music', price=dict(unit='output_second', rate='1e-12', currency='USD'))
    tiny = price_line(config, 'music', {'output_second': '1e-12'})
    large = price_line(dict(config, price=dict(unit='request', rate='10000', currency='USD')), 'image', {})
    batch = SpendQuote(count=3, inputFingerprint='0' * 64, lines=[large, tiny])
    assert batch.total('USD') == Decimal('30000.000000000000000000000003')
    assert batch.subtotals() == {'USD': batch.total('USD')}
    at = datetime.now(timezone.utc)
    calls = [SpendCall(id=uuid4(), projectId=project.id, ownerId=uuid4(), line=line, state=state,
                       calculated=line.amount if state == 'completed' else None, createdAt=at) for line in (large, tiny)]
    next_batch = SpendQuote(count=1, inputFingerprint='1' * 64, lines=[price_line(config, 'music', {'output_second': 1})])
    snapshot = ProjectSnapshot(project=project, spendCalls=calls, spendRequests=[
        dict(id=uuid4(), projectId=project.id, quote=next_batch, versions=[], createdAt=at)])
    summary = review_status(snapshot)
    assert summary[field] == Decimal('10000.000000000000000000000001')
    assert summary['available'] == Decimal('-1e-24')
    assert quote_view(snapshot, next_batch)['projectAfter'] == Decimal('10000.000000000001000000000001')
    pending = summary['pending'][0]
    assert pending['shortfall'] == Decimal('1.000000000001e-12')
    assert pending['suggestedCap'] == Decimal('10000.000000000002')
    raised = snapshot.model_copy(update={'project': project.model_copy(update={'spendPolicy': SpendPolicy(cap=pending['suggestedCap'])})})
    assert quote_view(raised, next_batch)['reason'] == 'ready'


def test_estimate_and_confirmed_usage_agree_on_a_full_precision_product():
    value = Decimal('999999999999.999999999999')
    expected = Decimal('999999999999999999999998.000000000000000000000001')
    config = dict(id=uuid4(), modelId='music', price=dict(unit='output_second', rate=value, currency='USD'))
    line = price_line(config, 'music', {'output_second': value})
    assert line.amount == expected
    call = SpendCall(id=uuid4(), projectId=uuid4(), ownerId=uuid4(), createdAt=datetime.now(timezone.utc), line=line)
    actual = SpendObservation(callId=call.id, state='completed', unit='output_second', usage=value)
    assert observed_call(call, actual).calculated == expected


def test_missing_metered_quantity_is_unknown_even_with_a_price():
    config = dict(id=uuid4(), modelId='speech', price=dict(unit='output_second', rate='0.01', currency='USD'))
    assert price_line(config, 'speech', {}).amount is None


def test_prior_unpriced_calls_explain_why_a_known_charge_cannot_use_the_cap():
    model = dict(id=uuid4(), modelId='image', price=dict(unit='request', rate='.4', currency='USD'))
    batch = SpendQuote(count=1, inputFingerprint='0' * 64, lines=[price_line(model, 'image', {})])
    assert spend_decision(dict(policy=SpendPolicy(cap='4'), unknown=1, available=Decimal(4)), batch) == 'prior_unknown'


def test_output_usage_and_late_provider_charge_replace_only_the_same_call():
    model = dict(id=uuid4(), modelId='music', price=dict(unit='output_second', rate='0.02', currency='USD'))
    call = SpendCall(id=uuid4(), projectId=uuid4(), ownerId=uuid4(), createdAt=datetime.now(timezone.utc),
                     line=price_line(model, 'music', {'output_second': 22}))
    def observation(**facts):
        return SpendObservation(callId=call.id, state='completed', **facts)
    measured = observed_call(call, observation(unit='output_second', usage=18, evidence='media'))
    assert measured.line.amount == Decimal('0.44') and measured.calculated == Decimal('0.36')
    reported = observation(unit='output_second', usage=18, evidence='provider', reported='0.35')
    corrected = observed_call(measured, reported)
    assert corrected.usageSource == 'provider' and corrected.accounted() == Decimal('0.35')
    assert observed_call(corrected, reported) == observed_call(corrected, observation(unit='output_second', usage=19, evidence='media')) == corrected
