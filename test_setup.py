"""Fresh checkout checks use downloaded tasks and tokenizers, without model calls."""
from collections import Counter

import pytest
import requests

from core import channels, count
from lab import batch, limits, reserve
from trial import references
import vault


@pytest.mark.parametrize('plan,n', [('quick',28),('meter',24),('fingerprint',216),
                                     ('echo',16),('context',14),('capacity',128)])
def test_offline_plan(plan,n):
    profiles=channels()
    tasks=batch(plan, profiles)
    assert len(tasks)==n
    assert 0<reserve(tasks,profiles)<=limits('default')[plan]
    if plan=='fingerprint':
        assert Counter(t['role'] for t in tasks)==dict(T=72,A=72,B=72)
        assert all('logprobs' not in t['params'] for t in tasks)
    if plan=='context':
        assert {t['size'] for t in tasks}=={4096,8192,16384,32768,65536,98304,127800}
        for task in tasks:
            assert count(task['prompt'],'o200k_base')==task['size']
            assert all(task['prompt'].count(x)==1 for x in task['expected'])


def test_probability_plan():
    tasks=references()
    assert Counter(t['role'] for t in tasks)==dict(A=72,B=72)
    assert all(t['params']['logprobs'] and t['params']['top_logprobs']==5 for t in tasks)
    assert 0<reserve(tasks,channels(preset='tier'))<=.06


def test_custom_roles():
    profiles=channels()
    for plan in ('quick','context','meter'):
        assert {t['role'] for t in batch(plan,profiles,custom=True)}=={'T','A'}
    assert count('MaaS 核验台','qwen3')>0
    assert count('MaaS 核验台',None) is None


def test_loopback_recompute(base_url):
    with requests.Session() as s:
        s.trust_env=False
        snap=s.get(base_url+'/api/snapshot',timeout=60).json()
        headers={'Origin':base_url,'X-Lab':snap['csrf']}
        assert s.post(base_url+'/api/recompute',json={},timeout=5).status_code==403
        read=s.get(base_url+'/api/reuse',timeout=60).json()
        fresh=s.post(base_url+'/api/recompute',headers=headers,json={},timeout=60).json()
        assert read['manifest']==fresh['manifest']
        assert read['signed']==len(vault.sealed())
        if not read['signed']:
            assert not read['experiments'] and read['native'] is None
            assert read['totals']['calls']==0
            for mode in ('plain','watch','lottery'):
                reply=s.post(base_url+'/api/planlive',headers=headers,json=dict(plan=mode,n=100),timeout=5)
                assert reply.status_code==400 and reply.json()['error']
