"""Validate the existing image gateway configuration without modifying it."""
import json
import os
from pathlib import Path

if not __debug__:
    raise RuntimeError('Validation requires Python without -O')

special = Path(os.getenv('CAMPUS_VISION_CONFIG', Path.home() / '.local/share/unirank-campus/campus.json'))
name = 'qwen4-35b-a3b'
model = 'newapi/' + name
endpoint = os.getenv('UNIRANK_MODEL_ENDPOINT')


def check(settings):
    assert settings['model'] == settings['small_model'] == model
    assert settings['enabled_providers'] == ['newapi']
    assert list(settings['provider']) == ['newapi']
    provider = settings['provider']['newapi']
    assert endpoint and provider['options']['baseURL'] == endpoint
    assert set(provider['options']) == {'baseURL','apiKey'}
    assert provider['options']['apiKey']
    assert provider['npm'] == '@ai-sdk/openai-compatible'
    assert list(provider['models']) == [name]
    item = provider['models'][name]
    assert item['attachment'] is True
    assert item['modalities'] == {'input': ['text', 'image'], 'output': ['text']}


def verify():
    settings = json.loads(special.read_text(encoding='utf-8'))
    check(settings)
    if settings.get('permission') != {'*': 'deny'}:
        raise ValueError('image permissions')
    return settings


if __name__ == '__main__':
    verify()
