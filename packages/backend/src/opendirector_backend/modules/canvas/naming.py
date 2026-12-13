"""Default names are allocated from the current project inside the creation transaction."""
from ...kernel.commands import Rejection


def require_title(title):
    if not title.strip():raise Rejection('INVALID_ARGUMENT','名称不能为空。',recovery='explicit_action')


def successor(number):
    # Titles are strings, so even a user-supplied very long suffix needs no numeric conversion.
    digits=list(number)
    for index in range(len(digits)-1,-1,-1):
        if digits[index]!='9':
            digits[index]=chr(ord(digits[index])+1)
            return ''.join(digits)
        digits[index]='0'
    return '1'+''.join(digits)


class NodeNames:
    def __init__(self,nodes,*,reserved=()):
        self.taken={node['title'] for node in nodes}|set(reserved)
        self.next={}

    def take(self,profile,title=None):
        if title is not None:
            require_title(title);self.taken.add(title);self.next.clear()
            return title
        label=profile['displayName'];prefix=label+' '
        if label not in self.next:
            suffixes=[name[len(prefix):] for name in self.taken if name.startswith(prefix)]
            numbers=[suffix for suffix in suffixes if suffix and suffix[0]!='0' and suffix.isascii() and suffix.isdigit()]
            largest=max(numbers,key=lambda n:(len(n),n),default='0')
            self.next[label]=successor(largest)
        number=self.next[label]
        while prefix+number in self.taken:number=successor(number)
        result=prefix+number;self.taken.add(result);self.next[label]=successor(number)
        return result
