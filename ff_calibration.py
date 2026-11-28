import math

def logit(p):
    if not 0<=p<=1:
        raise ValueError("Invalid probability")
    p=max(1e-6,min(1-1e-6,p))
    return math.log(p/(1-p))

def sigmoid(x):
    return 1/(1+math.exp(-max(-700,min(700,x))))

def fit(rows, penalty=1.0):
    if len(rows)!=100 or len({r["id"] for r in rows})!=100:
        raise ValueError("Exactly 100 unique calibration observations required")
    if penalty<=0 or any(r["outcome"] not in (0,1) for r in rows):
        raise ValueError("Invalid calibration input")
    x=[logit(r["probability"]) for r in rows]
    y=[r["outcome"] for r in rows]
    a,b=0.,1.
    for _ in range(100):
        p=[sigmoid(a+b*t) for t in x]
        w=[v*(1-v) for v in p]
        g0=sum(v-z for v,z in zip(p,y))+penalty*a
        g1=sum((v-z)*t for v,z,t in zip(p,y,x))+penalty*(b-1)
        h0=sum(w)+penalty
        h1=sum(v*t for v,t in zip(w,x))
        h2=sum(v*t*t for v,t in zip(w,x))+penalty
        det=h0*h2-h1*h1
        da=(h2*g0-h1*g1)/det
        db=(h0*g1-h1*g0)/det
        a-=da
        b-=db
        if max(abs(da),abs(db))<1e-9:
            return {"intercept":a,"slope":b,"penalty":penalty,"n":100}
    raise ValueError("Calibration did not converge")

def apply(p, frozen):
    return sigmoid(frozen["intercept"]+frozen["slope"]*logit(p))
