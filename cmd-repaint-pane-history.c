/*
 * Permission to use, copy, modify, and distribute this software for any
 * purpose with or without fee is hereby granted, provided that the above
 * copyright notice and this permission notice appear in all copies.
 *
 * THE SOFTWARE IS PROVIDED "AS IS" AND THE AUTHOR DISCLAIMS ALL WARRANTIES
 * WITH REGARD TO THIS SOFTWARE INCLUDING ALL IMPLIED WARRANTIES OF
 * MERCHANTABILITY AND FITNESS. IN NO EVENT SHALL THE AUTHOR BE LIABLE FOR
 * ANY SPECIAL, DIRECT, INDIRECT, OR CONSEQUENTIAL DAMAGES OR ANY DAMAGES
 * WHATSOEVER RESULTING FROM LOSS OF USE, DATA OR PROFITS, WHETHER IN AN
 * ACTION OF CONTRACT, NEGLIGENCE OR OTHER TORTIOUS ACTION, ARISING OUT OF
 * OR IN CONNECTION WITH THE USE OR PERFORMANCE OF THIS SOFTWARE.
 */

#include <sys/types.h>

#include <limits.h>
#include <stdlib.h>
#include <string.h>

#include "tmux.h"

#define REPAINT_MAX_BYTES (8 * 1024 * 1024)
#define REPAINT_MAX_DRIFT 128

static enum cmd_retval cmd_repaint_pane_history_exec(struct cmd *,
			   struct cmdq_item *);

const struct cmd_entry cmd_repaint_pane_history_entry = {
	.name = "repaint-pane-history",

	.args = { "S:d:t:w:", 1, 1, NULL },
	.usage = "-S start-line [-d drift] " CMD_TARGET_PANE_USAGE " -w width -",

	.target = { 't', CMD_FIND_PANE, 0 },
	.exec = cmd_repaint_pane_history_exec
};

struct cmd_repaint_pane_history_data {
	struct cmdq_item	*item;
	u_int			 pane;
	u_int			 width;
	u_int			 distance;
	u_int			 drift;
	int			 oversize;
};

struct cmd_repaint_pane_history_row {
	char	*before;
	char	*after;
};

/* Keep terminal controls other than SGR out of the input parser. */
static int
cmd_repaint_pane_history_valid(const char *line)
{
	const u_char		*p = (const u_char *)line;
	struct utf8_data	 ud;
	enum utf8_state		 state;

	while (*p != '\0') {
		if (*p == '\033' && p[1] == '[') {
			p += 2;
			while ((*p >= '0' && *p <= '9') || *p == ';' || *p == ':')
				p++;
			if (*p++ != 'm')
				return (0);
		} else if ((*p >= ' ' && *p <= '~') || *p == '\t')
			p++;
		else {
			state = utf8_open(&ud, *p++);
			while (state == UTF8_MORE && *p != '\0')
				state = utf8_append(&ud, *p++);
			if (state != UTF8_DONE)
				return (0);
		}
	}
	return (1);
}

static int
cmd_repaint_pane_history_matches(struct screen *s, u_int first,
    const struct cmd_repaint_pane_history_row *rows, u_int nrows)
{
	struct grid	*gd = s->grid;
	char		*line;
	u_int		 i;
	int		 match;

	for (i = 0; i < nrows; i++) {
		line = grid_string_cells(gd, 0, first + i, gd->sx, NULL,
		    GRID_STRING_EMPTY_CELLS|GRID_STRING_TRIM_SPACES, s);
		match = strcmp(line, rows[i].before) == 0;
		free(line);
		if (!match)
			return (0);
	}
	return (1);
}

/* Parse one physical row at a time and preserve its history metadata. */
static struct grid *
cmd_repaint_pane_history_render(struct screen *base, u_int first,
    const struct cmd_repaint_pane_history_row *rows, u_int nrows)
{
	struct grid		*gd = base->grid, *replacement;
	struct grid_line	*new;
	const struct grid_line	*old;
	struct grid_cell	 gc, previous;
	struct input_ctx	*ictx;
	struct screen		 scratch;
	char			*line;
	u_int			 i, x;
	int			 flags, same;

	replacement = grid_create(gd->sx, nrows, 0);
	screen_init(&scratch, gd->sx, 2, 0);
	memcpy(scratch.tabs, base->tabs, bitstr_size(gd->sx));
	ictx = input_init(NULL, NULL, NULL, NULL);
	for (i = 0; i < nrows; i++) {
		if (!cmd_repaint_pane_history_valid(rows[i].after))
			break;
		scratch.cx = scratch.cy = 0;
		input_reset(ictx, 0);
		input_parse_screen(ictx, &scratch, NULL, NULL,
		    (const u_char *)rows[i].after, strlen(rows[i].after));
		new = grid_get_line(scratch.grid, 0);
		if (scratch.cy != 0 || new->cellused > gd->sx)
			break;
		old = grid_peek_line(gd, first + i);
		if (old->flags & GRID_LINE_HYPERLINK) {
			flags = GRID_STRING_EMPTY_CELLS|GRID_STRING_TRIM_SPACES;
			line = grid_string_cells(scratch.grid, 0, 0, gd->sx, NULL,
			    flags, &scratch);
			same = strcmp(line, rows[i].before) == 0;
			free(line);
			for (x = 0; same && x < new->cellused; x++) {
				grid_get_cell(gd, x, first + i, &previous);
				if (previous.link == 0)
					continue;
				grid_get_cell(scratch.grid, x, 0, &gc);
				if (gc.data.width != previous.data.width ||
				    gc.data.size != previous.data.size ||
				    memcmp(gc.data.data, previous.data.data,
				    gc.data.size) != 0)
					continue;
				gc.link = previous.link;
				grid_set_cell(scratch.grid, x, 0, &gc);
			}
		}
		new->flags |= old->flags & (GRID_LINE_WRAPPED|
		    GRID_LINE_START_OUTPUT|GRID_LINE_START_PROMPT);
		new->time = old->time;
		grid_duplicate_lines(replacement, i, scratch.grid, 0, 1);
		grid_clear_lines(scratch.grid, 0, 1, 8);
	}
	input_free(ictx);
	screen_free(&scratch);
	if (i == nrows)
		return (replacement);
	grid_destroy(replacement);
	return (NULL);
}

static void
cmd_repaint_pane_history_apply(struct cmd_repaint_pane_history_data *request,
    char *data, size_t len)
{
	struct cmdq_item			*item = request->item;
	struct window_pane			*wp;
	struct grid				*gd, *replacement;
	struct cmd_repaint_pane_history_row	*rows;
	char					*p, *end;
	long long				 start, top, bottom, y, found = -1;
	u_int					 lines = 0, nrows, i;

	wp = window_pane_find_by_id(request->pane);
	if (wp == NULL || SCREEN_IS_ALTERNATE(&wp->base) ||
	    screen_size_x(&wp->base) != request->width) {
		cmdq_error(item, "pane no longer matches the requested screen");
		return;
	}
	gd = wp->base.grid;
	if (len == 0 || data[len - 1] != '\n' || memchr(data, '\0', len)) {
		cmdq_error(item, "expected newline-terminated pairs of rows");
		return;
	}
	for (p = data; p < data + len; p++) {
		if (*p == '\n')
			lines++;
	}
	if (lines % 2 != 0) {
		cmdq_error(item, "expected newline-terminated pairs of rows");
		return;
	}
	nrows = lines / 2;
	if (nrows > gd->hsize) {
		cmdq_error(item, "row range is not in pane history");
		return;
	}
	start = (long long)gd->hsize - request->distance;
	top = start - request->drift;
	if (top < 0)
		top = 0;
	bottom = start + request->drift;
	if (bottom > gd->hsize - nrows)
		bottom = gd->hsize - nrows;
	rows = xcalloc(nrows, sizeof *rows);
	data[len - 1] = '\0';
	for (i = 0; i < nrows; i++) {
		rows[i].before = strsep(&data, "\n");
		rows[i].after = strsep(&data, "\n");
		end = rows[i].before + strlen(rows[i].before);
		while (end > rows[i].before && end[-1] == ' ')
			*--end = '\0';
	}
	for (y = top; y <= bottom; y++) {
		if (!cmd_repaint_pane_history_matches(&wp->base, y, rows, nrows))
			continue;
		if (found != -1) {
			cmdq_error(item, "multiple matching ranges in pane history");
			goto out;
		}
		found = y;
	}
	if (found == -1) {
		cmdq_error(item, "no matching range in pane history");
		goto out;
	}
	replacement = cmd_repaint_pane_history_render(&wp->base, found, rows, nrows);
	if (replacement == NULL) {
		cmdq_error(item, "invalid or overlong replacement row");
		goto out;
	}
	window_copy_update_history_rows(wp, found, replacement, nrows);
	grid_duplicate_lines(gd, found, replacement, 0, nrows);
	grid_destroy(replacement);
	cmdq_print(item, "%lld %u", found - gd->hsize, nrows);

out:
	free(rows);
}

static void
cmd_repaint_pane_history_read(__unused struct client *c,
    __unused const char *path, int error, int closed, struct evbuffer *buffer,
    void *data)
{
	struct cmd_repaint_pane_history_data	*request = data;
	size_t					 len = EVBUFFER_LENGTH(buffer);

	if (!closed) {
		if (request->oversize || len > REPAINT_MAX_BYTES) {
			request->oversize = 1;
			evbuffer_drain(buffer, len);
		}
		return;
	}
	if (request->oversize || len > REPAINT_MAX_BYTES)
		cmdq_error(request->item, "repaint input exceeds 8 MiB");
	else if (error != 0)
		cmdq_error(request->item, "read repaint input: %s", strerror(error));
	else
		cmd_repaint_pane_history_apply(request, EVBUFFER_DATA(buffer), len);
	cmdq_continue(request->item);
	free(request);
}

static enum cmd_retval
cmd_repaint_pane_history_exec(struct cmd *self, struct cmdq_item *item)
{
	struct args				*args = cmd_get_args(self);
	struct window_pane			*wp = cmdq_get_target(item)->wp;
	struct cmd_repaint_pane_history_data	*request;
	char					*cause;
	long long				 width, start, drift = 0;

	if (args_get(args, 't') == NULL || strcmp(args_string(args, 0), "-") != 0) {
		cmdq_error(item, "an explicit target pane and stdin are required");
		return (CMD_RETURN_ERROR);
	}
	width = args_strtonum(args, 'w', 1, INT_MAX, &cause);
	if (cause != NULL) {
		cmdq_error(item, "width %s", cause);
		goto fail;
	}
	start = args_strtonum(args, 'S', -INT_MAX, -1, &cause);
	if (cause != NULL) {
		cmdq_error(item, "start line %s", cause);
		goto fail;
	}
	if (args_has(args, 'd')) {
		drift = args_strtonum(args, 'd', 0, REPAINT_MAX_DRIFT, &cause);
		if (cause != NULL) {
			cmdq_error(item, "drift %s", cause);
			goto fail;
		}
	}
	request = xcalloc(1, sizeof *request);
	request->item = item;
	request->pane = wp->id;
	request->width = width;
	request->distance = -start;
	request->drift = drift;
	file_read(cmdq_get_client(item), "-", cmd_repaint_pane_history_read, request);
	return (CMD_RETURN_WAIT);

fail:
	free(cause);
	return (CMD_RETURN_ERROR);
}
