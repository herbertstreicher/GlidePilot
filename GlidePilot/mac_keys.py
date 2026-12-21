"""macOS virtual key codes from HIToolbox/Events.h, shared by Live and Review."""
CODES={"a":0,"s":1,"d":2,"f":3,"h":4,"g":5,"z":6,"x":7,"c":8,"v":9,"b":11,"q":12,
       "w":13,"e":14,"r":15,"y":16,"t":17,"1":18,"2":19,"3":20,"4":21,"6":22,"5":23,
       "leftbracket":33,"rightbracket":30,"plus":24,"9":25,"7":26,"minus":27,"8":28,"0":29,"o":31,"u":32,"i":34,
       "p":35,"enter":36,"l":37,"j":38,"k":40,"comma":43,"slash":44,"n":45,"m":46,
       "period":47,"tab":48,"space":49,"backspace":51,"escape":53,"home":115,"pageup":116,
       "delete":117,"end":119,"pagedown":121,"left":123,"right":124,"down":125,"up":126}
CODES.update(equal=24, quote=39, semicolon=41, backslash=42, grave=50,
             numpaddecimal=65, numpadmultiply=67, numpadplus=69, numpadclear=71,
             numpaddivide=75, numpadenter=76, numpadminus=78, numpadequal=81)
CODES.update({f'numpad{n}':code for n,code in enumerate((82,83,84,85,86,87,88,89,91,92))})
CODES.update({f'f{n}':code for n,code in enumerate(
    (122,120,99,118,96,97,98,100,101,109,103,111,105,107,113,106,64,79,80,90),1)})
