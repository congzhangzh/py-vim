# The README's demo: colours, Vim editing (ciw, :s, u), a menu, the help overview, a split with
# Chinese and Japanese text, Simple mode. Recorded in a box (docs/record-demo.sh: demo@demo-box,
# made-up files in docs/demo/files/), so nothing of the recording machine shows.
# Re-record with:  docs/record-demo.sh docs/demo.tape   (bump Output for a new version)
Output demo.v1.gif
Set Shell bash
Set FontSize 16
Set Width 1240
Set Height 700
Set Padding 16
Set TypingSpeed 70ms
Set Theme "Builtin Dark"

Hide
Type "clear"
Enter
Sleep 300ms
Show

# open at a line, as agents print it
Type "py-vim shop.py:12:5"
Sleep 300ms
Enter
Sleep 2.5s

# rename the function under the cursor: ciw, then :s everywhere
Type "ciw"
Sleep 400ms
Type "basket_total"
Escape
Sleep 1s
Type ":%s/total(items)/basket_total(items)/g"
Sleep 500ms
Enter
Sleep 1.5s
Type "u"
Sleep 1.2s
Ctrl+R
Sleep 1.2s

# the menu bar (Alt+letter) and the help overview of the keys
Alt+e
Sleep 2s
Escape
Sleep 500ms
Type ":help"
Enter
Sleep 3s
Screenshot demo.v1.png
Escape
Sleep 800ms

# a split: notes in three languages beside the code
Type ":vs notes.md"
Enter
Sleep 2.5s
Type "jjA ✓"
Escape
Sleep 1.5s
Type ":wqa"
Enter
Sleep 1s

# Simple mode: no modes, Ctrl+S saves, Ctrl+Q quits
Type "py-vim --simple notes.md"
Enter
Sleep 2s
Down 5
Type "- done: the receipt adds up"
Enter
Sleep 800ms
Ctrl+S
Sleep 1.2s
Ctrl+Q
Sleep 1s
