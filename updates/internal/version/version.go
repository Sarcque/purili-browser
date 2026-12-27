// Package version orders Purili versions, such as "16.0.4-2": the Tor Browser
// version it is built on, then Purili's own revision of that build.
package version

import (
	"fmt"
	"regexp"
	"strconv"
	"strings"
)

var (
	upstreamRE = regexp.MustCompile(`^(0|[1-9]\d{0,5})(\.(0|[1-9]\d{0,5})){1,3}$`)
	revisionRE = regexp.MustCompile(`^[1-9]\d{0,5}$`)
)

type Version struct {
	Upstream string
	Revision int
	parts    [4]int
}

// ParseUpstream accepts stable Tor Browser versions only. Alphas such as
// "17.0a2" are refused.
func ParseUpstream(s string) (Version, error) {
	if !upstreamRE.MatchString(s) {
		return Version{}, fmt.Errorf("%q is not a stable Tor Browser version", s)
	}
	v := Version{Upstream: s}
	for i, p := range strings.Split(s, ".") {
		v.parts[i], _ = strconv.Atoi(p)
	}
	return v, nil
}

func Parse(s string) (Version, error) {
	up, rev, ok := strings.Cut(s, "-")
	if !ok || !revisionRE.MatchString(rev) {
		return Version{}, fmt.Errorf("%q is not a Purili version", s)
	}
	v, err := ParseUpstream(up)
	if err != nil {
		return Version{}, err
	}
	v.Revision, _ = strconv.Atoi(rev)
	return v, nil
}

func (v Version) String() string {
	if v.Revision == 0 {
		return v.Upstream
	}
	return fmt.Sprintf("%s-%d", v.Upstream, v.Revision)
}

// Compare returns -1, 0 or 1. "16.0" and "16.0.0" are equal.
func (v Version) Compare(o Version) int {
	for i := range v.parts {
		if v.parts[i] != o.parts[i] {
			if v.parts[i] < o.parts[i] {
				return -1
			}
			return 1
		}
	}
	switch {
	case v.Revision < o.Revision:
		return -1
	case v.Revision > o.Revision:
		return 1
	}
	return 0
}
