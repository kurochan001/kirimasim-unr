module xgap(input logic clk, rst_n, en, ld);
  logic at_start = 1'b1;
  logic [1:0] s;
  logic [1:0] t;
  logic flag;
  always_ff @(posedge clk) at_start <= 1'b0;
  always_ff @(posedge clk) begin
    if (!rst_n) begin
      t <= 2'b00;
      flag <= 1'b0;
    end else begin
      if (ld) s <= 2'b00; else s <= s;
      if (en) t <= s;
      case (t)
        2'b00, 2'b01, 2'b10, 2'b11: ;
        default: flag <= 1'b1;
      endcase
    end
  end
  as_reset: assume property (@(posedge clk) !at_start || !rst_n);
  c_run: cover property (@(posedge clk) !at_start && rst_n);
  c_flag: cover property (@(posedge clk) !at_start && rst_n && flag);
endmodule
