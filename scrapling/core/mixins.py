from re import compile as re_compile

from scrapling.core._types import Any, Dict

# The characters `cssselect` reads as part of a `#id`: ASCII letters, digits, `_`, `-`, and anything non-ASCII.
_PLAIN_CSS_ID = re_compile(r"(?:[A-Za-z0-9_-]|[^\x00-\x7F])+")


def _css_id_selector(value: str) -> str:
    """Write an id as `#id`, or as `[id="..."]` when it holds characters that mean something else in CSS.

    Ids like `re.compile`, `cite_note-:0` or `:r1:` would be read as a class, a pseudo-class, or a syntax error.
    """
    if _PLAIN_CSS_ID.fullmatch(value):
        return f"#{value}"

    from scrapling.parser import _escape_css_string  # Imported here because the parser imports this module

    return f'[id="{_escape_css_string(value)}"]'


def _xpath_string(value: str) -> str:
    """Write a value as an XPath string literal. XPath 1.0 has no escape, so both quote types need `concat()`."""
    if "'" not in value:
        return f"'{value}'"
    if '"' not in value:
        return f'"{value}"'
    return "concat(" + ', "\'", '.join(f"'{part}'" for part in value.split("'")) + ")"


class SelectorsGeneration:
    """
    Functions for generating selectors
    Trying to generate selectors like Firefox or maybe cleaner ones!? Ehm
    Inspiration: https://searchfox.org/mozilla-central/source/devtools/shared/inspector/css-logic.js#591
    """

    # Note: This is a mixin class meant to be used with Selector.
    # The methods access Selector attributes (._root, .parent, .attrib, .tag, etc.)
    # through self, which will be a Selector instance at runtime.

    def _general_selection(self: Any, selection: str = "css", full_path: bool = False) -> str:
        """Generate a selector for the current element.
        :return: A string of the generated selector.
        """
        if self._is_text_node(self._root):
            return ""

        selectorPath = []
        target = self
        css = selection.lower() == "css"
        while target is not None:
            if target.parent:
                # `cssselect` can't reliably unescape a backslash, so CSS skips such an id and uses the position
                if target.attrib.get("id") and not (css and "\\" in target.attrib["id"]):
                    # id is enough
                    if css:
                        part = _css_id_selector(target.attrib["id"])
                    elif full_path:
                        part = f"*[@id={_xpath_string(target.attrib['id'])}]"
                    else:
                        part = f"[@id={_xpath_string(target.attrib['id'])}]"
                    selectorPath.append(part)
                    if not full_path:
                        return " > ".join(reversed(selectorPath)) if css else "//*" + "/".join(reversed(selectorPath))
                else:
                    part = f"{target.tag}"
                    # We won't use classes anymore because I some websites share exact classes between elements
                    # classes = target.attrib.get('class', '').split()
                    # if classes and css:
                    #     part += f".{'.'.join(classes)}"
                    # else:
                    counter: Dict[str, int] = {}
                    position = 1
                    for child in target.parent.children:
                        counter.setdefault(child.tag, 0)
                        counter[child.tag] += 1
                        if child._root == target._root:
                            position = counter[child.tag]

                    if counter[target.tag] > 1:
                        part += f":nth-of-type({position})" if css else f"[{position}]"

                    selectorPath.append(part)
                target = target.parent
                if target is None or target.tag == "html":
                    return " > ".join(reversed(selectorPath)) if css else "//" + "/".join(reversed(selectorPath))
            else:
                break

        return " > ".join(reversed(selectorPath)) if css else "//" + "/".join(reversed(selectorPath))

    @property
    def generate_css_selector(self: Any) -> str:
        """Generate a CSS selector for the current element
        :return: A string of the generated selector.
        """
        return self._general_selection()

    @property
    def generate_full_css_selector(self: Any) -> str:
        """Generate a complete CSS selector for the current element
        :return: A string of the generated selector.
        """
        return self._general_selection(full_path=True)

    @property
    def generate_xpath_selector(self: Any) -> str:
        """Generate an XPath selector for the current element
        :return: A string of the generated selector.
        """
        return self._general_selection("xpath")

    @property
    def generate_full_xpath_selector(self: Any) -> str:
        """Generate a complete XPath selector for the current element
        :return: A string of the generated selector.
        """
        return self._general_selection("xpath", full_path=True)
