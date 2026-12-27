package version

import "testing"

func TestOrder(t *testing.T) {
	order := []string{"9.0.1-9", "15.0.26-1", "16.0-1", "16.0.4-1", "16.0.4-2", "16.0.4-10", "16.0.10-1", "17.0-1"}
	for i := range order {
		for j := range order {
			a, err := Parse(order[i])
			if err != nil {
				t.Fatal(err)
			}
			b, _ := Parse(order[j])
			want := 0
			if i < j {
				want = -1
			} else if i > j {
				want = 1
			}
			if got := a.Compare(b); got != want {
				t.Errorf("%s vs %s = %d, want %d", a, b, got, want)
			}
		}
	}
}

func TestRefused(t *testing.T) {
	for _, s := range []string{"", "16", "16.0", "16.0.4", "17.0a2-1", "16.0.4-0", "16.0.4-01", "016.0-1", "16.0.4-1/../x", "16.0.4-1\n", "1.2.3.4.5-1"} {
		if _, err := Parse(s); err == nil {
			t.Errorf("%q accepted", s)
		}
	}
}
