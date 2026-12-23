"""Find eligible baselines within the supplied local run collection or verified ZIP."""
from dataclasses import dataclass
from core import API, PRESETS, read

@dataclass(frozen=True)
class Sources:
    tier: tuple[str,...]
    standard: tuple[str,...]
    # A full trial and its own calibration must be selected as a pair.
    controls: dict[str,str]

    @property
    def plain(self):
        return self.tier[-1] if self.tier else None

    @property
    def base(self):
        return next(reversed(self.controls), None)

    def control_for(self, meta):
        ref=meta.get('reference')
        pinned=(meta.get('secondary') or {}).get('control') or meta.get('control')
        if meta['id'] in self.controls:
            return meta['id']
        if pinned:
            if self.controls.get(pinned)!=ref:
                raise ValueError('已指定的完整对照与参考不一致')
            return pinned
        prior=[key for key,value in self.controls.items() if value==ref and key<meta['id']]
        return prior[-1] if prior else None

def fingerprint_preset(meta):
    if meta['plan']!='fingerprint' or meta.get('custom'):return None
    ch=meta['channels']
    for name in ('tier','default'):
        if all(ch[k]['url']==API and ch[k]['model']==PRESETS[name][k] for k in 'TAB'):
            return name
    return None

def discover(runs):
    from trial import DESIGN
    ready={k:v for k,v in sorted(runs.items()) if read(v.path/'state.json')['status']=='finished'}
    groups={'tier':[],'default':[]}
    controls={}
    for rid,run in ready.items():
        m=run.meta
        kind=fingerprint_preset(m)
        if kind:groups[kind].append(rid)
        if m['plan']!='blind' or m.get('design')!=list(map(list, DESIGN)):continue
        ref=m['reference']
        if ref not in ready:continue
        train=ready[ref]
        if train.meta['plan']!='calibrate' or m['bank']['ref_head']!=train.head:continue
        if any(m['channels'][k]!=train.meta['channels'][k] for k in 'AB'):continue
        controls[rid]=ref
    return Sources(tuple(groups['tier']),tuple(groups['default']),controls)
