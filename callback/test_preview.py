import pytest
from fastapi import HTTPException
from starlette.requests import Request

import preview as mod


def make_request(host='peg.example.com', origin='https://peg.example.com', client='192.0.2.10',
                 forwarded=None):
    headers=[(b'host',host.encode()),(b'origin',origin.encode())]
    if forwarded:
        headers.append((b'x-forwarded-for',forwarded.encode()))
    return Request({
        'type':'http',
        'method':'POST',
        'path':'/voice',
        'headers':headers,
        'query_string':b'',
        'scheme':'https',
        'client':(client,12345),
        'server':(host,443),
    })


def test_render_origin_and_host_are_checked(monkeypatch):
    monkeypatch.setenv('PUBLIC_ORIGIN','https://peg.example.com')
    monkeypatch.delenv('RENDER_EXTERNAL_URL',raising=False)
    mod.verify_site_request(make_request())
    with pytest.raises(HTTPException) as wrong_origin:
        mod.verify_site_request(make_request(origin='https://other.example.com'))
    assert wrong_origin.value.status_code==403
    with pytest.raises(HTTPException) as wrong_host:
        mod.verify_site_request(make_request(host='other.example.com'))
    assert wrong_host.value.status_code==403


def test_public_origin_must_use_https(monkeypatch):
    monkeypatch.setenv('PUBLIC_ORIGIN','http://peg.example.com')
    monkeypatch.delenv('RENDER_EXTERNAL_URL',raising=False)
    with pytest.raises(HTTPException) as error:
        mod.verify_site_request(make_request())
    assert error.value.status_code==503


def test_rate_limit_uses_forwarded_client_ip(monkeypatch):
    mod.rate_windows.clear()
    monkeypatch.setenv('VOICE_REQUESTS_PER_MINUTE','1')
    mod.enforce_rate_limit(make_request(forwarded='192.0.2.11, 10.0.0.4'),'VOICE')
    with pytest.raises(HTTPException) as limited:
        mod.enforce_rate_limit(make_request(forwarded='192.0.2.11, 10.0.0.5'),'VOICE')
    assert limited.value.status_code==429
    mod.enforce_rate_limit(make_request(forwarded='192.0.2.12, 10.0.0.4'),'VOICE')
