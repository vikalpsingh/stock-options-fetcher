from nifty3.diagnostics import request_failure


def test_provider_secrets_redacted_and_location_present():
    try:
        raise RuntimeError('api_key=SECRET access_token=SECRET')
    except RuntimeError as exc:
        result=request_failure(exc,'generate')
    assert 'SECRET' not in str(result)
    assert 'generate / RuntimeError / test_nifty3_diagnostics.py:' in result['error']


def test_uncertain_execution_never_claims_no_orders():
    result=request_failure(TimeoutError('private broker response'),'place')
    assert 'an order may already exist' in result['error']
    assert 'No order submission' not in result['error']


def test_token_failure_has_actionable_instruction():
    TokenException=type('TokenException',(Exception,),{})
    result=request_failure(TokenException('secret'),'preview')
    assert 'Reconnect' in result['error']
    assert 'secret' not in result['error']
