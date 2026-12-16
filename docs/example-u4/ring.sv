module ring(input logic clk, en);
  logic [1:0] q = 2'd0;
  logic ready = 1'b0;
  always_ff @(posedge clk) begin
    ready <= en && (q == 2'd1);
    if (en) begin
      case (q)
        2'd0: q <= 2'd1;
        2'd1: q <= 2'd2;
        2'd2: if (q[0]) q <= 2'd1; else q <= 2'd0;
        2'd3: q <= 2'd0;
      endcase
    end
  end

  // Two-valued, pre-edge reference conditions for the expression and the transitions.
  cp_skipped: cover property (@(posedge clk) !en);
  cp_rhs_false: cover property (@(posedge clk) en && (q != 2'd1));
  cp_rhs_true: cover property (@(posedge clk) en && (q == 2'd1));
  cp_arc_01: cover property (@(posedge clk) en && (q == 2'd0));
  cp_arc_12: cover property (@(posedge clk) en && (q == 2'd1));
  cp_arc_20: cover property (@(posedge clk) en && (q == 2'd2) && !q[0]);
  cp_arc_21: cover property (@(posedge clk) en && (q == 2'd2) && q[0]);
  cp_state_3: cover property (@(posedge clk) q == 2'd3);
endmodule
