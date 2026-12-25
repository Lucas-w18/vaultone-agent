# slugify(text, max_len=40) -> str

Turns a product title into a URL slug.

1. Accented Latin letters become plain ASCII (é -> e, ñ -> n, ü -> u). Other non-ASCII characters are dropped.
2. Lowercase everything.
3. "&" becomes the word "and".
4. Any run of characters that are not a-z or 0-9 becomes a single hyphen.
5. No hyphen at the start or the end.
6. If the slug is longer than max_len, cut it at the last hyphen at or before max_len (so no word is split);
   if there is no such hyphen, cut at max_len. Then apply rule 5 again.
7. An empty result becomes "item".
