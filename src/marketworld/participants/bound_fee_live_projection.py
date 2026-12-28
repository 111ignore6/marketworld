"""Versioned own live fee projection for one committed bound writer session.

Paid deltas come from authoritative actual settlement journal postings matched
against the newly committed raw normalized trades. No offline trace/replay
against the writer. Not mounted as legacy API; no cross-entrant receipt cache.
"""
from __future__ import annotations

import hashlib
import json
from bisect import bisect_left
from dataclasses import asdict, dataclass
from typing import Any

from marketworld.evaluation.fee_settlement_trace_v2 import FeeReceiptV2
from marketworld.market.accounting import JournalEntry
from marketworld.market.fee_policy import ACCOUNT_CARRY_FEE_POLICY
from marketworld.participants.service import ParticipantPrincipal, RunManager
from marketworld.runs.experiment import FeeBoundExperimentConfig, FeeExecutionBinding, RunStatus
from marketworld.storage.fee_execution_init import PreparedFeeExecution
from marketworld.storage.hybrid_writer import _HybridWriteStore
from marketworld.storage.sqlite import StorageError
from marketworld.storage.wire_schema import TRADES

FEE_DENOMINATOR=10000
RESERVE_RULE="unit-share-ceil-v1"
SOURCE="authoritative-committed-journal-projection-v2"
_TRADE_NAMES=tuple(name for name,_ in TRADES)


def _require(condition: bool, detail: str) -> None:
    if not condition:raise StorageError(detail)


def _digest(value: object) -> str:
    return hashlib.sha256(json.dumps(value,sort_keys=True,separators=(",",":"),allow_nan=False).encode()).hexdigest()


def _int(value: Any, minimum: int=0) -> int:
    if type(value) is not int or value<minimum:raise StorageError('invalid live fee integer')
    return value


def _text(value: Any) -> str:
    if type(value) is not str or not value:raise StorageError('invalid live fee identifier')
    return value


def _hash(value: Any) -> str:
    if type(value) is not bytes or len(value)!=32:raise StorageError('invalid live durable event hash')
    return value.hex()


@dataclass(frozen=True,slots=True)
class _CutIdentity:
    current_tick:int
    market_revision:int
    head_sequence:int
    head_sha256:str


@dataclass(frozen=True,slots=True)
class BoundFeeWindowCutV2:
    """Trusted bridge value; participant_id internal, all other data own only."""
    run_id:str
    participant_id:str
    fee_execution_binding:FeeExecutionBinding
    fee_policy:str
    fee_bps:int
    fee_denominator:int
    reserve_rule:str
    settlement_provenance:str
    current_tick:int
    market_revision:int
    head_sequence:int
    head_sha256:str
    own_cash_minor:int
    reserved_cash_minor:int
    available_cash_minor:int
    own_fee_remainder:int
    own_cumulative_paid_fee_minor:int
    receipts:tuple[FeeReceiptV2,...]
    request_cursor:tuple[int,int]
    next_cursor:tuple[int,int]
    has_more:bool
    cut_identity_sha256:str
    cut_sha256:str

    def own_wire(self) -> dict[str,object]:
        """Explicit new wire projection, no account ID or other participants."""
        record=asdict(self)
        record.pop('participant_id')
        return record

    def verify(self) -> bool:
        """Check canonical frozen page and identity digests (not origin attestation)."""
        wire=self.own_wire()
        identity={k:v for k,v in wire.items() if k not in {
            'receipts','request_cursor','next_cursor','has_more','cut_identity_sha256','cut_sha256',
        }}
        page={k:v for k,v in wire.items() if k!='cut_sha256'}
        return self.cut_identity_sha256==_digest(identity) and self.cut_sha256==_digest(page)


def _journal_legs(entry: JournalEntry, row: dict[str,Any], active_order: str, active_pid: str,
                  previous: dict[str,int], fee_bps: int) -> tuple[tuple[str,FeeReceiptV2],tuple[str,FeeReceiptV2]]:
    """Read actual debit/credit legs, then check their carry transition.

    Deliberately NOT an independent fee reconstruction or engine fee calculator.
    Fee amount is extracted from committed actual journal postings.
    """
    buyer=_text(row['buyer_id']);seller=_text(row['seller_id']);symbol=_text(row['instrument_id']);tid=_text(row['trade_id'])
    bid=_text(row['buy_order_id']);ask=_text(row['sell_order_id'])
    px=_int(row['price_ticks'],1);qty=_int(row['quantity'],1);n=px*qty
    _require(buyer!=seller and buyer in previous and seller in previous and bid!=ask and ((active_order==bid and active_pid==buyer) or (active_order==ask and active_pid==seller)),'durable fill not associated with accepted active order')
    _require(entry.reason=='trade_settlement' and entry.reference_id==tid and len(entry.postings)==5,'authoritative journal trade reference differs')
    b,s,pool,bpos,spos=entry.postings
    _require((b.account_id,b.asset)==(buyer,'CASH') and (s.account_id,s.asset)==(seller,'CASH') and (pool.account_id,pool.asset)==('SYSTEM:FEES','CASH') and (bpos.account_id,bpos.asset,bpos.delta)==(buyer,'POSITION:'+symbol,qty) and (spos.account_id,spos.asset,spos.delta)==(seller,'POSITION:'+symbol,-qty),'authoritative paid journal legs differ from durable trade')
    _require(type(b.delta) is int and type(s.delta) is int and type(pool.delta) is int,'invalid authoritative paid journal integer')
    buyer_fee=-b.delta-n;seller_fee=n-s.delta
    _require(buyer_fee>=0 and seller_fee>=0 and buyer_fee+seller_fee==pool.delta,'authoritative fee pool posting differs')
    def side_receipt(pid,oid,side,paid):
        before=previous[pid];after=before+n*fee_bps-paid*FEE_DENOMINATOR
        _require(0<=after<FEE_DENOMINATOR,'actual paid leg fails carry transition')
        previous[pid]=after
        return pid,FeeReceiptV2(_int(row['sequence'],1),_int(row['trade_index']),tid,symbol,oid,side,px,qty,_int(row['executed_at']),n,paid,before,after,oid!=active_order)
    return side_receipt(buyer,bid,'buy',buyer_fee),side_receipt(seller,ask,'sell',seller_fee)


class BoundFeeLiveProjection:
    """One operator-held writer-session projector bound to authenticated entrant.

    Construct at exact committed genesis before history. Reopening at mid-run
    deliberately not supported yet (would need separately audited restoration).
    Incremental suffix scans, only entrant receipts retained. All methods are
    short synchronous local reads under manager lock, never network waits.
    """
    def __init__(self, manager:RunManager, context:PreparedFeeExecution, entrant:ParticipantPrincipal):
        if type(context) is not PreparedFeeExecution:raise ValueError('verified bound execution context required')
        self._manager=manager;self._context=context;self._entrant=entrant;self._failed=False
        self._receipts:list[FeeReceiptV2]=[];self._keys:list[tuple[int,int]]=[]
        self._carry:dict[str,int]={};self._fees:dict[str,int]={}
        self._last_page_cut: _CutIdentity|None=None
        self._last_page_identity: str|None=None
        with manager._lock:
            store=manager._store
            if not isinstance(store,_HybridWriteStore):raise ValueError('live fee projection requires actual hybrid writer')
            self._store=store
            self._run=manager._run_for(context.config.run_id)
            if type(self._run.config) is not FeeBoundExperimentConfig or self._run.config!=context.config:raise ValueError('live fee projection requires exact bound run')
            self._require_entrant(entrant)
            opening=self._capture_locked();_require(opening.current_tick==0 and self._run.status is RunStatus.RUNNING,'attach live fee projection at committed genesis only')
            start=context.verify_store_opening(store)
            # No already-traded/rejected/advanced head can initialize this cache.
            for event in store.iter_timeline(context.config.run_id,include_trades=True,after_sequence=start):
                _require(event['event_type']=='checkpoint_created' and event['tick']==0 and not event['trades'],'live fee projector cannot attach to an in-progress run')
            genesis=context.genesis()
            for p in genesis.participants:
                account=self._run.account(p.participant_id)
                _require(account.fee_remainder==0,'opening fee remainder not zero')
                self._carry[p.participant_id]=0;self._fees[p.participant_id]=0
            _require(self._run._market.fee_revenue_minor==0,'opening fee revenue not zero')
            journal=self._run._market._exchange._ledger._journal
            expected_opening={p.participant_id for p in genesis.participants if p.cash_minor or any(p.positions.values())}
            seen=set()
            for entry in journal:
                _require(entry.reason=='account_opening' and entry.reference_id in expected_opening and entry.reference_id not in seen,'actual genesis journal includes nonopening record')
                seen.add(entry.reference_id)
            _require(seen==expected_opening,'opening journal roster differs')
            self._journal_count=len(journal)
            _require(self._capture_locked()==opening,'genesis cut changed')
            self._anchor=opening

    def _require_entrant(self,principal:ParticipantPrincipal)->None:
        if principal is not self._entrant or principal.run_id!=self._context.config.run_id or RunManager.OBSERVATION_SCOPE not in principal.scopes:
            raise PermissionError('bound own observation principal required')
        # Principal dataclass alone is forgeable. Trusted host must have obtained
        # this exact principal object via manager.authenticate(), not fabricated it.
        if not any(p is principal for p in self._manager._principals_by_digest.values()):
            raise PermissionError('manager-authenticated own principal required')

    def _capture_locked(self)->_CutIdentity:
        manager=self._manager;store=self._store;run=self._run
        _require(manager._store is store and manager._run_for(run.config.run_id) is run and run.config==self._context.config,'live writer/run identity changed')
        _require(not store._connection.in_transaction and not store._group_active,'cannot expose fees during transaction/group')
        _require(run.status in (RunStatus.RUNNING, RunStatus.COMPLETED),'invalid live bound run status')
        manager._check_fresh(run)
        head=store.timeline_head_sequence(run.config.run_id)
        row=store.timeline_record(run.config.run_id,head,include_trades=False)
        if row is None:raise StorageError('missing live committed fee head')
        _require(row['sequence']==head and not store._connection.in_transaction,'fee head read incomplete')
        return _CutIdentity(run.current_tick,run.market_revision,head,_hash(row['event_hash']))

    @staticmethod
    def _expected_cut(expected_tick:int,expected_head_sequence:int,expected_head_sha256:str,expected_market_revision:int)->_CutIdentity:
        tick=_int(expected_tick);seq=_int(expected_head_sequence,1);revision=_int(expected_market_revision)
        _require(type(expected_head_sha256) is str and len(expected_head_sha256)==64 and all(c in '0123456789abcdef' for c in expected_head_sha256),'invalid expected durable cut hash')
        return _CutIdentity(tick,revision,seq,expected_head_sha256)

    def _advance_locked(self,expected:_CutIdentity)->None:
        _require(not self._failed,'live fee projector failed; no continuation')
        _require(self._capture_locked()==expected,'stale or mismatched requested fee cut')
        anchor=self._anchor
        if expected.head_sequence==anchor.head_sequence:
            _require(expected==anchor,'same durable head changed tick/revision')
            return
        _require(expected.head_sequence>anchor.head_sequence,'fee projection cannot move to older head')
        # Stage delta state only; any failed association poisons this instance
        # and commits no own receipts. No replay or reconstruction of orderbook.
        carries=self._carry.copy();fees=self._fees.copy();own=[];journal_count=self._journal_count
        journal=self._run._market._exchange._ledger._journal
        entries=journal._iter_from(journal_count)
        last=anchor.head_sequence;previous=anchor.head_sha256
        try:
            with self._store.snapshot():
                reader=self._store._reader(self._context.config.run_id)
                _require(reader.head==expected.head_sequence and _hash(reader.head_hash)==expected.head_sha256,'writer snapshot cutoff differs')
                old=reader.timeline_at(anchor.head_sequence)
                _require(old is not None and _hash(old[12])==anchor.head_sha256,'prior fee anchor no longer exists')
                for raw, fills in reader.events(anchor.head_sequence+1,expected.head_sequence):
                    event=self._store._record(raw,(),bytes.fromhex(previous),False)
                    seq=_int(event['sequence'],1)
                    _require(seq==last+1 and (raw[11] is None or _hash(raw[11])==previous),'incremental durable event chain differs')
                    if fills:
                        payload=event['payload']
                        _require(event['event_type']=='submit_order' and event['accepted'] is True and isinstance(payload,dict),'journal settlement attached to unaccepted event')
                        active_order=_text(payload['order_id']);active_pid=_text(event['participant_id'])
                        active_side=payload.get('side');active_symbol=payload.get('instrument_id')
                        _require(active_side in ('buy','sell') and event['request_hash']==RunManager._request_fingerprint(payload),'accepted action payload identity differs')
                        for idx,raw_trade in enumerate(fills):
                            _require(len(raw_trade)==len(_TRADE_NAMES),'invalid normalized trade shape')
                            row=dict(zip(_TRADE_NAMES,raw_trade,strict=True))
                            _require(row['run_id']==self._context.config.run_id and _int(row['sequence'],1)==seq and _int(row['trade_index'])==idx and _int(row['executed_at'])==event['tick'],'actual durable fill coordinate differs')
                            _require(row['instrument_id']==active_symbol and row['buy_order_id' if active_side=='buy' else 'sell_order_id']==active_order,'actual durable fill side/symbol differs from triggering order')
                            try:entry=next(entries)
                            except StopIteration as exc:raise StorageError('committed trade missing actual paid journal posting') from exc
                            journal_count+=1
                            _require(entry.entry_id==f'J{journal_count:012d}','actual paid journal cursor gap')
                            for pid,receipt in _journal_legs(entry,row,active_order,active_pid,carries,self._context.config.fee_bps):
                                fees[pid]+=receipt.paid_fee_minor
                                if pid==self._entrant.participant_id:own.append(receipt)
                    last=seq;previous=_hash(event['event_hash'])
                _require(last==expected.head_sequence and previous==expected.head_sha256 and next(entries,None) is None and journal_count==len(journal),'durable head or authoritative paid journal suffix incomplete')
            _require(self._capture_locked()==expected,'actual cut changed during fee projection')
            for pid,value in carries.items():
                _require(self._run.account(pid).fee_remainder==value,'actual authoritative account remainder differs')
            _require(self._run._market.fee_revenue_minor==sum(fees.values()),'actual authoritative system fee pool differs')
            keys=[(r.sequence,r.trade_index) for r in own]
            _require(keys==sorted(set(keys)) and (not self._keys or not keys or self._keys[-1]<keys[0]),'duplicate or reordered own fee cursor')
        except BaseException:
            self._failed=True
            raise
        self._carry=carries;self._fees=fees;self._journal_count=journal_count
        self._receipts.extend(own);self._keys.extend(keys);self._anchor=expected

    def sync_committed(self, *,expected_tick:int,expected_head_sequence:int,
                       expected_head_sha256:str,expected_market_revision:int)->None:
        """Optional trusted history/background amortization hook. Returns no accounts."""
        expected=self._expected_cut(expected_tick,expected_head_sequence,expected_head_sha256,expected_market_revision)
        with self._manager._lock:self._advance_locked(expected)

    def freeze_own_cut(self,principal:ParticipantPrincipal,*,cursor_sequence:int,cursor_trade_index:int,
                       expected_tick:int,expected_head_sequence:int,expected_head_sha256:str,
                       expected_market_revision:int,limit:int=256)->BoundFeeWindowCutV2:
        """After-background/predecision or terminal own paid page, same fixed cut.

        Host can obtain all pages for the SAME identity before publishing; if
        has_more, never skip or advance to next decision. No lock across HTTP.
        """
        expected=self._expected_cut(expected_tick,expected_head_sequence,expected_head_sha256,expected_market_revision)
        seq=_int(cursor_sequence,1);index=_int(cursor_trade_index);limit=_int(limit,1)
        _require(limit<=256 and seq<=expected.head_sequence+1 and (seq!=expected.head_sequence+1 or index==0),'invalid live own fee cursor')
        with self._manager._lock:
            self._require_entrant(principal)
            _require(self._capture_locked()==expected,'actual fee cut differs')
            if index:
                event=self._store.timeline_record(self._context.config.run_id,seq,include_trades=True)
                _require(event is not None and isinstance(event['trades'],(tuple,list)) and index<len(event['trades']),'invalid durable trade-index cursor')
            self._advance_locked(expected)
            start=bisect_left(self._keys,(seq,index));selected=tuple(self._receipts[start:start+limit]);more=start+len(selected)<len(self._receipts)
            next_cursor=self._keys[start+len(selected)] if more else (expected.head_sequence+1,0)
            account=self._run.account(principal.participant_id)
            _require(account.fee_remainder==self._carry[principal.participant_id] and self._capture_locked()==expected,'same-window own fee snapshot changed')
            identity={'run_id':principal.run_id,'fee_execution_binding':self._context.config.fee_execution_binding.record(),'fee_policy':ACCOUNT_CARRY_FEE_POLICY,'fee_bps':self._context.config.fee_bps,'fee_denominator':FEE_DENOMINATOR,'reserve_rule':RESERVE_RULE,'settlement_provenance':SOURCE,'current_tick':expected.current_tick,'market_revision':expected.market_revision,'head_sequence':expected.head_sequence,'head_sha256':expected.head_sha256,'own_cash_minor':account.cash_minor,'reserved_cash_minor':account.reserved_cash_minor,'available_cash_minor':account.available_cash_minor,'own_fee_remainder':account.fee_remainder,'own_cumulative_paid_fee_minor':self._fees[principal.participant_id]}
            identity_sha=_digest(identity);page_sha=_digest({**identity,'cut_identity_sha256':identity_sha,'receipts':[asdict(x) for x in selected],'request_cursor':(seq,index),'next_cursor':next_cursor,'has_more':more})
            if self._last_page_cut==expected and self._last_page_identity!=identity_sha:
                self._failed=True
                raise StorageError('same durable fee cut own identity changed between pages')
            self._last_page_cut=expected;self._last_page_identity=identity_sha
            return BoundFeeWindowCutV2(principal.run_id,principal.participant_id,self._context.config.fee_execution_binding,ACCOUNT_CARRY_FEE_POLICY,self._context.config.fee_bps,FEE_DENOMINATOR,RESERVE_RULE,SOURCE,expected.current_tick,expected.market_revision,expected.head_sequence,expected.head_sha256,account.cash_minor,account.reserved_cash_minor,account.available_cash_minor,account.fee_remainder,self._fees[principal.participant_id],selected,(seq,index),next_cursor,more,identity_sha,page_sha)
