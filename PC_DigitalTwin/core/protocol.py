"""
S800 Serial Protocol Parser — stateless line parser for board responses.
"""


class ProtocolParser:
    """Stateless parser for S800 board serial protocol lines."""

    @staticmethod
    def parse(line):
        """
        Returns dict: {'type': 'event'|'response'|'pong'|'error'|'unknown',
                       'category': str, 'data': any, 'raw': str}
        """
        result = {'type': 'unknown', 'category': None, 'data': None, 'raw': line}
        s = line.strip()
        if not s:
            return result
        upper = s.upper()

        # Events: *EVT:...
        if upper.startswith('*EVT:'):
            result['type'] = 'event'
            rest = upper[5:]

            if rest.startswith('DISP '):
                result['category'] = 'DISP'
                parts = rest[5:].strip().split()
                if len(parts) >= 2:
                    data = {'chars': parts[0][:8], 'dp_hex': parts[1][:2]}
                    # Extended format: *EVT:DISP <chars> <dp> <hour> <min> <sec>
                    if len(parts) >= 5:
                        try:
                            data['hour'] = int(parts[2])
                            data['minute'] = int(parts[3])
                            data['second'] = int(parts[4])
                        except ValueError:
                            pass
                    result['data'] = data
                elif len(parts) == 1:
                    result['data'] = {'chars': parts[0][:8], 'dp_hex': '00'}

            elif rest.startswith('LED '):
                result['category'] = 'LED'
                try:
                    result['data'] = int(rest[4:].strip()[:2], 16)
                except ValueError:
                    result['data'] = 0

            elif rest.startswith('KEY '):
                result['category'] = 'KEY'
                result['data'] = rest[4:].strip()

            elif rest.startswith('MODE '):
                result['category'] = 'MODE'
                result['data'] = rest[5:].strip()

            elif rest.startswith('EDIT '):
                result['category'] = 'EDIT'
                edit_parts = rest[5:].strip().split(None, 1)
                result['data'] = {
                    'target': edit_parts[0] if edit_parts else '',
                    'value': edit_parts[1] if len(edit_parts) > 1 else ''
                }

            elif rest.startswith('ALARM_OFF'):
                result['category'] = 'ALARM_OFF'

            elif rest.startswith('ALARM'):
                result['category'] = 'ALARM'

        # *PONG response
        elif upper.startswith('*PONG '):
            result['type'] = 'pong'
            try:
                result['data'] = int(upper[6:].strip())
            except ValueError:
                result['data'] = 0

        # Error
        elif upper.startswith('ERROR'):
            result['type'] = 'error'
            result['data'] = s[5:].strip()

        # OK response (may have payload)
        elif upper.startswith('OK'):
            result['type'] = 'response'
            data = s[2:].strip()
            # Distinguish *GET response formats:
            #   YYYY.MM.DD → DATE   HH.MM.SS → TIME/ALARM
            if len(data) == 10 and data[4] == '.' and data[7] == '.':
                result['category'] = 'OK_DATE'
            elif len(data) == 8 and data[2] == '.' and data[5] == '.':
                result['category'] = 'OK_TIME'
            else:
                result['category'] = 'OK'
            result['data'] = data if data else ''

        # Bare ON/OFF — *GET:DISPLAY response (no OK prefix!)
        elif upper == 'ON' or upper == 'OFF':
            result['type'] = 'response'
            result['category'] = 'DISPLAY'
            result['data'] = (upper == 'ON')

        # Bare LEFT/RIGHT — *GET:FORMAT response (no OK prefix!)
        elif upper == 'LEFT' or upper == 'RIGHT':
            result['type'] = 'response'
            result['category'] = 'FORMAT'
            result['data'] = upper

        return result
