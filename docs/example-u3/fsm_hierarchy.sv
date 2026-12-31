module fsm_seen #(parameter logic ENABLE = 1'b1)(input logic clk, en);
  logic hi = 1'b0;
  logic lo = 1'b0;
  logic seen10 = 1'b0;
  logic seen11 = 1'b0;
  wire advance = en && ENABLE;
  wire decoded10;
  decode u(hi, lo, decoded10);

  always_ff @(posedge clk) begin
    if (advance) begin
      hi <= en ? (!hi && lo) : hi;
      lo <= !hi && !lo;
    end
    if (decoded10) seen10 <= 1'b1;
    if (hi && lo) seen11 <= 1'b1;
  end

  ap: assert property (@(posedge clk) advance && !lo && !hi |=> lo);
  am: assume property (@(posedge clk) !(hi && lo));
  cp: cover property (@(posedge clk) decoded10);
endmodule

module decode(input logic a, b, output logic yes);
  always_comb begin
    if (a) yes = !b;
    else yes = 1'b0;
  end
endmodule
