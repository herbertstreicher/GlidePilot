"""Local estimate of Live time plus reported Responses usage at Standard rates."""
import re

from action_models import TERRA, SOL, ASTRA, short_name
import host

ALERT_FILE = host.DATA / 'spend-alert.txt'
ALERT_MENU = 'Show alert at estimated $2 per session'
VIDEO_CENTS_PER_MINUTE = 7
# https://developers.openai.com/api/docs/pricing
RATE = {TERRA: 1, SOL: 2, ASTRA: 8}
FINAL = ('response.completed', 'response.done', 'response.failed',
         'response.cancelled', 'response.incomplete')


def count(value):
    if type(value) is not int or not 0 <= value <= 100_000_000:
        raise ValueError
    return value


def price(model, usage):
    """Return cost in 1/20 microdollars. Cache reads and writes are disjoint."""
    total = count(usage['input_tokens'])
    output = count(usage['output_tokens'])
    detail = usage.get('input_tokens_details') or {}
    cached = count(detail.get('cached_tokens', 0))
    writes = count(detail.get('cache_write_tokens', 0))
    split = detail.get('cache_write_tokens_details') or {}
    long_write = count(split.get('ttl_12h_tokens', 0))
    short_write = count(split.get('ttl_30m_tokens', writes - long_write))
    if short_write + long_write != writes or cached + writes > total:
        raise ValueError
    base = 20 * (total - cached - writes) + cached + 25 * short_write + 50 * long_write
    extended = total > 272_000
    units = RATE[model] * (base * (2 if extended else 1) + output * (150 if extended else 100))
    return units, dict(input_tokens=total, output_tokens=output, cached_tokens=cached,
                       write_tokens=writes, long_writes=long_write,
                       ordinary_tokens=total-cached-writes,
                       partial='cached_tokens' not in detail or bool(writes and not split))


class Estimate:
    def __init__(self, log, alert=False):
        self.log, self.alert = log, alert
        self.seen, self.missing, self.pending = set(), set(), set()
        self.last_model = {}
        self.units = 0
        self.partial = False

    def observe(self, event, *, worker=0):
        kind = event.get('type')
        if kind != 'response.created' and kind not in FINAL:
            return
        response = event.get('response') or {}
        rid = (event.get('response_id') or response.get('id')) if isinstance(response, dict) else None
        if not isinstance(rid, str) or not rid:
            self.partial = True
            return
        if rid in self.seen:
            return
        if kind == 'response.created':
            self.pending.add(rid)
            return
        self.pending.discard(rid)
        try:
            model = re.sub(r'-\d{4}-\d{2}-\d{2}$', '', response['model'])
            units, info = price(model, response['usage'])
        except (ValueError, KeyError, TypeError, AttributeError):
            if rid not in self.missing:
                self.log('cost.missing')
                self.missing.add(rid)
            return
        self.seen.add(rid)
        self.missing.discard(rid)
        self.units += units
        self.partial |= info['partial']
        target=short_name(model).lower()
        self.log('cost.usage', worker=worker, target=target, **info)
        if worker:
            first=self.last_model.get(worker)!=model
            self.last_model[worker]=model
            # A tenth of a dollar for one first response is a useful local
            # signal. This is not a spending cap and never stops a request.
            if first and units>=2_000_000:
                self.log('cost.restart',worker=worker,target=target,
                         input_tokens=info['input_tokens'],cached_tokens=info['cached_tokens'])
                return True
        return False

    def stats(self, seconds):
        # Round only the combined total. No stopping or changing the time limit.
        amount = self.units * 60 + seconds * VIDEO_CENTS_PER_MINUTE * 200_000
        cents = (amount + 6_000_000) // 12_000_000
        return dict(estimate=f'≈${cents//100}.{cents%100:02d}',
                    partial=self.partial or bool(self.missing or self.pending),
                    alert=self.alert and amount >= 200 * 12_000_000)
