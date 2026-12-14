import numpy as np
from scipy.optimize import brentq
def shin(odds):
    pi=1/np.asarray(odds,float); S=pi.sum()
    def f(z): return (np.sqrt(z*z+4*(1-z)*pi*pi/S)-z).sum()/(2*(1-z))-1
    try: z=brentq(f,0,0.4)
    except ValueError: return pi/S
    p=(np.sqrt(z*z+4*(1-z)*pi*pi/S)-z)/(2*(1-z)); return p/p.sum()
def power(odds):
    pi=1/np.asarray(odds,float)
    k=brentq(lambda k:(pi**k).sum()-1,0.5,3); return pi**k
