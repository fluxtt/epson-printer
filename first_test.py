from escpos.printer import Win32Raw

PRINTER = "EPSON TM-T20III Receipt"

p = Win32Raw(PRINTER, profile="TM-T20II")
p.open()

p.set(align="center", bold=True, double_height=True, double_width=True)
p.text("IT WORKS\n")
p.set(align="left", bold=False, normal_textsize=True)
p.text("-" * 48 + "\n")
p.text("Printed from Python on Windows\n\n")
p.qr("https://github.com/fluxtt", size=6)
p.cut()

p.close()