import ast
from pathlib import Path
from types import SimpleNamespace
import pytest
from openai_credentials import replacement, input_html


def test_unrelated_save_ignores_autofilled_value():
    assert replacement({'openai_api_key':['wrong-broker-key']}) is None
    assert replacement({}) is None


@pytest.mark.parametrize('values', [[], [''], ['broker-key'], ['sk-***'], ['sk-one','sk-two']])
def test_invalid_explicit_replacement_rejected(values):
    with pytest.raises(ValueError):
        replacement({'replace_openai_api_key':['yes'],'openai_api_key':values})


def test_explicit_replacement_and_blank_inputs():
    assert replacement({'replace_openai_api_key':['yes'],'openai_api_key':['','sk-synthetic']})=='sk-synthetic'
    assert 'value=""' in input_html() and 'autocomplete="new-password"' in input_html()


def test_actual_form_env_function_preserves_existing_key():
    # Extract only the pure form function; never import app or runtime databases.
    tree=ast.parse(Path('app.py').read_text(encoding='utf-8-sig'))
    function=next(n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name=='set_kite_env')
    env={'OPENAI_API_KEY':'sk-original-synthetic'}
    scope=dict(os=SimpleNamespace(environ=env), first=lambda form,key: (form.get(key) or [''])[0],
               BAD_KITE_API_KEYS=set(),DEFAULT_KITE_ENV={})
    exec(compile(ast.Module(body=[function],type_ignores=[]),'isolated','exec'),scope)
    scope['set_kite_env']({'openai_api_key':['autofilled-other-key'],'api_key':['broker-synthetic']})
    assert env['OPENAI_API_KEY']=='sk-original-synthetic'
    scope['set_kite_env']({'openai_api_key':['sk-new-synthetic'],'replace_openai_api_key':['yes']})
    assert env['OPENAI_API_KEY']=='sk-new-synthetic'
