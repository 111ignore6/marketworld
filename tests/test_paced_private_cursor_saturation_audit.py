"""Bounded durable cursor audit; confirms store pagination, not same-window host coverage."""

def test_private_fill_cursor_saturation() -> None:
    from marketworld.market.instruments import InstrumentSpec
    from marketworld.market.models import Side
    from marketworld.participants.service import RunManager
    from marketworld.runs.experiment import ExperimentConfig
    from marketworld.scenarios.economic_trial import RUN_ID
    from marketworld.scenarios.windows import ENTRANT
    from marketworld.storage.sqlite import SQLiteStore
    s=SQLiteStore(":memory:")
    m=RunManager(s)
    m.create_run(ExperimentConfig(RUN_ID,1,(InstrumentSpec("F01","F01",initial_price_ticks=100),),130,fee_bps=5))
    e=m.authenticate(RUN_ID,m.register_participant(RUN_ID,ENTRANT,100000,{}))
    b=m.authenticate(RUN_ID,m.register_participant(RUN_ID,"background-seller",100000,{"F01":5000}))
    m.start_run(RUN_ID);m.advance_run(RUN_ID,121)
    cursor=(s.timeline_head_sequence(RUN_ID)+1,0)
    for i in range(300):
      x=m.submit_order(b,f"a{i}",f"ask{i}","F01",Side.SELL,100,1)
      assert x.accepted and not x.trades, (i,x)
    x=m.submit_order(e,"buy300","entrant:buy300","F01",Side.BUY,100,300)
    assert x.accepted and len(x.trades)==300,(x.accepted,len(x.trades))
    p=m.fills(e,*cursor,limit=256)
    print("first",len(p.fills),p.has_more,p.next_sequence,p.next_trade_index)
    cursor=(p.next_sequence,p.next_trade_index)
    ids={f.trade_id for f in p.fills}
    q=m.fills(e,*cursor,limit=256)
    print("second",len(q.fills),q.has_more,q.next_sequence,q.next_trade_index)
    assert not ids.intersection(f.trade_id for f in q.fills)
    ids.update(f.trade_id for f in q.fills)
    assert len(ids)==300
    cursor=(q.next_sequence,q.next_trade_index)
    # unrelated actions can consume page scan without own fills 
    for i in range(2100):
      x=m.submit_order(b,f"r{i}",f"rest{i}","F01",Side.SELL,101,1)
      assert x.accepted and not x.trades, (i,x)
    x=m.submit_order(e,"buy-after-gap","entrant:buy-after-gap","F01",Side.BUY,101,1)
    assert x.accepted and len(x.trades)==1
    p=m.fills(e,*cursor,limit=256)
    print("gap first",len(p.fills),p.has_more,p.next_sequence,p.next_trade_index)
    q=m.fills(e,p.next_sequence,p.next_trade_index,limit=256)
    print("gap second",len(q.fills),q.has_more,q.next_sequence,q.next_trade_index)
    assert len(p.fills)==0 and p.has_more and len(q.fills)==1
    assert s.verify_hash_chain(RUN_ID)
    print("unique total",len(ids|{q.fills[0].trade_id}),"chain true")
    