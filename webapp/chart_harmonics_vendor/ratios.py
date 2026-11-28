"""Adapted from Joffrey's HarmonicPatterns (MIT); see README.md and LICENSE."""
# AB/XA, BC/AB, CD/BC, AD/XA. Cypher uses CD/XC for the last ratio.
PATTERNS = {
    'gartley': ((.618,.618),(.382,.886),(1.13,1.618),(.786,.786)),
    'bat': ((.382,.5),(.382,.886),(1.618,2.618),(.886,.886)),
    'butterfly': ((.786,.786),(.382,.886),(1.618,2.24),(1.27,1.27)),
    'crab': ((.382,.618),(.382,.886),(2.618,3.618),(1.618,1.618)),
    'shark': ((.5,.886),(1.13,1.618),(1.618,2.24),(.886,1.13)),
    'cypher': ((.382,.786),(1.272,1.414),None,(.786,.786)),
}


def matches(points,tolerance=.03):
    x,a,b,c,d=points
    if not all((a-x,b-a,c-b,d-c)) or not all(u*v<0 for u,v in zip((a-x,b-a,c-b),(b-a,c-b,d-c))):return []
    ratios=(abs(b-a)/abs(a-x),abs(c-b)/abs(b-a),abs(d-c)/abs(c-b),abs(d-a)/abs(a-x))
    found=[]
    for name,bounds in PATTERNS.items():
        values=ratios if name!='cypher' else (*ratios[:3],abs(d-c)/abs(c-x) if c!=x else float('inf'))
        if all(bound is None or bound[0]*(1-tolerance)<=v<=bound[1]*(1+tolerance) for v,bound in zip(values,bounds)):
            found.append(name)
    return found
