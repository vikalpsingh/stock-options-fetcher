"""Explicit secret replacement; unrelated form saves never change the key."""


def replacement(form):
    if 'yes' not in (form.get('replace_openai_api_key') or []):
        return None
    values = {str(value).strip() for value in form.get('openai_api_key', []) if str(value).strip()}
    if len(values) != 1:
        raise ValueError('Enter one new OpenAI API key, or untick Replace OpenAI API key.')
    value = values.pop()
    if not value.startswith('sk-') or any(c.isspace() for c in value) or '*' in value or '…' in value:
        raise ValueError('Enter an unmasked OpenAI API key; existing key was preserved.')
    return value


def input_html():
    # Never embed the saved secret, even in hidden tabs or returned error pages.
    return ('<label><span>New OPENAI_API_KEY (leave blank to keep saved key)</span>'
            '<input type="password" name="openai_api_key" value="" autocomplete="new-password" spellcheck="false"></label>'
            '<label><input type="checkbox" name="replace_openai_api_key" value="yes"> '
            'Replace OpenAI API key</label>')
