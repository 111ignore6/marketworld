from policy import Frame, Position, OwnOrder, Quote, Policy

# Pure synthetic interface fixtures, not a market simulation.
def f(r, bid=10000, ask=10020, pos=(), orders=(), adverse=(), available=100000000, max_actions=16):
    return Frame(r,180,max_actions,5,100000000,available,(Quote("X",bid,ask,50,40),),pos,orders,adverse)

p=Policy()
for r in range(1,12):
    assert p.choose(f(r))==[]
# Rising quote with acceptable spread and fee.
a = p.choose(f(12, 11200, 11220))
assert a and a[0]["side"]=="buy" and a[0]["quantity"]<=40, a
assert p.choose(f(13,11200,11220,(Position("X",40,0),),adverse=("X",)))[0]["side"]=="sell"
assert p.choose(f(14,11200,11220,(Position("X",40,20),),orders=(OwnOrder("prev","X"),)) )==[{"kind":"cancel","order_id":"prev"}]
# Invariant: adverse symbol stays blocked. Exit can never exceed available shares.
assert p.choose(f(15,11200,11220,(Position("X",70,25),)))[0]["quantity"]==45
# Missing quote -> no invention, holding persists.
assert p.choose(Frame(16,180,16,5,100000000,100000000,(),(Position("X",70,0),),()))==[]
for r in range(17,135): p.choose(f(r))
assert p.choose(f(135,pos=(Position("X",75,15),)))[0]["quantity"]==50
print("synthetic pure fixture assertions passed")

assert p.choose(Frame(136,180,16,5,100000000,100000000,(Quote("X",10000,None,50,None),),(Position("X",20,0),),()))[0]["quantity"]==20
print("one-sided voluntary exit passed")
