import { sanitizeHtml } from './sanitizeHtml';

const parse = (html) => {
  const d = document.createElement('div');
  d.innerHTML = html;
  return d;
};

describe('sanitizeHtml', () => {
  it('keeps Telegram-like formatting and turns newlines into <br>', () => {
    const out = sanitizeHtml('<b>Bold</b> and <i>it</i>\nline 2 <code>abc</code>');
    expect(out).toBe('<b>Bold</b> and <i>it</i><br>line 2 <code>abc</code>');
  });

  it('removes every attribute except a safe link', () => {
    const out = parse(sanitizeHtml('<b onclick=x style="color:red">a</b><a href="https://t.me/x" onmouseover=y>l</a>'));
    expect(out.querySelector('b').attributes.length).toBe(0);
    const a = out.querySelector('a');
    expect(a.getAttribute('href')).toBe('https://t.me/x');
    expect(a.getAttribute('onmouseover')).toBeNull();
    expect(a.getAttribute('rel')).toContain('noopener');
  });

  it('drops script-like links and unsafe elements', () => {
    const out = parse(sanitizeHtml('<a href="javascript:alert(1)">x</a><img src=x onerror=alert(1)><svg onload=alert(1)></svg><script>alert(1)</script><iframe srcdoc="x"></iframe>'));
    expect(out.querySelector('a').hasAttribute('href')).toBe(false);
    expect(out.querySelector('img, svg, script, iframe')).toBeNull();
  });

  it('unwraps unknown tags but keeps their text', () => {
    expect(sanitizeHtml('<div><marquee>hi</marquee></div>')).toBe('hi');
  });

  it('rich mode keeps page structure and safe images only', () => {
    const out = parse(sanitizeHtml('<h2>T</h2><p>x</p><ul><li>a</li></ul><img src="https://a/b.png" onerror=1><img src="http://a/b.png">', { rich: true }));
    expect(out.querySelector('h2')).not.toBeNull();
    expect(out.querySelectorAll('img').length).toBe(1);
    expect(out.querySelector('img').getAttribute('onerror')).toBeNull();
  });

  it('keeps the text after a stray closing tag', () => {
    expect(sanitizeHtml('Player </div>X sent you 100 $CITY')).toBe('Player X sent you 100 $CITY');
  });

  it('rich mode keeps uploaded pictures and a safe text colour', () => {
    const out = parse(sanitizeHtml('<img src="/api/media/announcements/ab12.png"><img src="//evil.com/x.png"><img src="/api/media/../x"><font color="#ff0000">red</font><span style="color: rgb(0, 128, 0); background:url(x)">g</span><span style="color: expression(alert(1))">bad</span>', { rich: true }));
    expect(Array.from(out.querySelectorAll('img')).map((i) => i.getAttribute('src'))).toEqual(['/api/media/announcements/ab12.png']);
    expect(out.querySelector('font').getAttribute('style')).toBe('color: #ff0000');
    const spans = out.querySelectorAll('span');
    expect(spans[0].getAttribute('style')).toBe('color: rgb(0, 128, 0)');
    expect(spans[1].hasAttribute('style')).toBe(false);
  });
});
